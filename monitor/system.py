"""Readings about the computer itself: temperatures, graphics card, drives, ping and addresses.

Everything here is a small direct call. NVIDIA's own library is left out on purpose, because loading it costs 20 MB.
Windows offers no processor temperature to normal programs, so that one comes from HWiNFO when it is running.
"""
from __future__ import annotations

import ctypes as C
import os
import platform
import random
import re
import socket
import string
import struct
import sys
import time
import winreg
from ctypes import wintypes as W

import psutil

from .native import ask_device
from .shell import CommandError, run

_k32 = C.WinDLL("kernel32", use_last_error=True)
_k32.GetDriveTypeW.argtypes = [W.LPCWSTR]
_ip = C.WinDLL("iphlpapi")
_ip.IcmpCreateFile.restype = W.HANDLE
_ip.IcmpSendEcho.argtypes = [W.HANDLE, W.DWORD, C.c_char_p, W.WORD, C.c_void_p, C.c_void_p, W.DWORD, W.DWORD]
_ip.IcmpCloseHandle.argtypes = [W.HANDLE]

PING_TARGET = "1.1.1.1"
_HWINFO = r"Software\HWiNFO64\VSB"
_STALE = 30                 # seconds without an update mean HWiNFO is closed


class SystemSnapshot:
    __slots__ = ("host", "os", "boot", "cpu_name", "cpu_temp", "gpu_name", "gpu_temp", "gpu_load", "gpu_used", "gpu_total",
                 "ram", "drives", "ping", "local_ip", "public_ip", "online", "hwinfo")

    def __init__(self):
        for name in self.__slots__:
            setattr(self, name, None)
        self.drives = []


class Drive:
    __slots__ = ("letter", "model", "total", "free", "temp", "spins")

    def __init__(self, letter, model="", total=0, free=0, temp=None, spins=False):
        self.letter, self.model, self.total, self.free = letter, model, total, free
        self.temp, self.spins = temp, spins


# ---------------------------------------------------------------- HWiNFO

def read_hwinfo(now=None):
    """[(sensor, label, text, number)] that HWiNFO publishes for desktop gadgets, or [] when it is not running."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _HWINFO) as key:
            _, count, changed = winreg.QueryInfoKey(key)
            if (now or time.time()) - (changed / 1e7 - 11644473600) > _STALE:
                return []
            raw = dict(winreg.EnumValue(key, n)[:2] for n in range(count))
    except OSError:
        return []
    out = []
    for name in raw:
        n = name[6:]
        if name.startswith("Sensor") and n.isdigit():
            try:
                number = float(str(raw.get("ValueRaw" + n)).replace(",", "."))
            except ValueError:
                continue
            out.append((str(raw[name]), str(raw.get("Label" + n, "")), str(raw.get("Value" + n, "")), number))
    return out


def _celsius(text, number):
    return (number - 32) / 1.8 if "°F" in text else number


def from_hwinfo(rows):
    """{cpu_temp, gpu_*, drive_temps} as far as HWiNFO reports them."""
    out, drive_temps, cpu, available = {}, {}, {}, None
    for sensor, label, text, number in rows:
        low, hot = label.lower(), "°" in text
        if hot and sensor.startswith("CPU"):
            rank = 0 if "tctl" in low or "package" in low else 1
            cpu.setdefault(rank, _celsius(text, number))
        elif hot and sensor.startswith("S.M.A.R.T."):
            for letter in re.findall(r"([A-Z]):", sensor[sensor.rfind("["):] if "[" in sensor else ""):
                drive_temps.setdefault(letter, _celsius(text, number))
        elif sensor.startswith("GPU") and "NVIDIA" in sensor:
            out.setdefault("gpu_name", sensor.split(": ")[1].removeprefix("NVIDIA "))
            if hot and "hot" not in low and "junction" not in low:
                out.setdefault("gpu_temp", _celsius(text, number))
            elif "core load" in low:
                out["gpu_load"] = number
            elif "memory allocated" in low:
                out["gpu_used"] = number * (1 << 20)
            elif "memory available" in low:
                available = number * (1 << 20)
    if available is not None and "gpu_used" in out:
        out["gpu_total"] = out["gpu_used"] + available
    if cpu:
        out["cpu_temp"] = cpu[min(cpu)]
    out["drive_temps"] = drive_temps
    return out


def parse_smi(text):
    """The same GPU values from one line of nvidia-smi."""
    parts = [p.strip() for p in text.strip().splitlines()[0].split(",")]
    number = [float(p) if re.fullmatch(r"[\d.]+", p) else None for p in parts[1:]]
    mib = lambda v: None if v is None else v * (1 << 20)        # noqa: E731
    return {"gpu_name": parts[0].removeprefix("NVIDIA "), "gpu_temp": number[0], "gpu_load": number[1],
            "gpu_used": mib(number[2]), "gpu_total": mib(number[3])}


# ---------------------------------------------------------------- drives (no administrator rights needed)

def _disk_number(letter):
    return struct.unpack_from("III", ask_device(rf"\\.\{letter}:", 0x2D1080, b"", 12))[1]


def _disk_query(number, prop):
    return ask_device(rf"\\.\PhysicalDrive{number}", 0x2D1400, struct.pack("III", prop, 0, 0), 1024)


def drive_model(letter):
    try:
        b = _disk_query(_disk_number(letter), 0)
        at = struct.unpack_from("I", b, 16)[0]
        return b[at:b.index(b"\0", at)].decode("ascii", "replace").strip() if at else ""
    except (OSError, ValueError, struct.error):
        return ""


def drive_spins(letter):
    """True for a hard disk, False for an SSD."""
    try:
        return bool(_disk_query(_disk_number(letter), 7)[8])
    except (OSError, IndexError, struct.error):
        return False


def drive_temp(letter):
    try:
        b = _disk_query(_disk_number(letter), 52)
        value = struct.unpack_from("h", b, 26)[0] if struct.unpack_from("H", b, 12)[0] else 0
        return value if 0 < value < 130 else None
    except (OSError, struct.error):
        return None


def fixed_letters():
    mask = _k32.GetLogicalDrives()
    return [c for n, c in enumerate(string.ascii_uppercase) if mask >> n & 1 and _k32.GetDriveTypeW(c + ":\\") == 3]


# ---------------------------------------------------------------- network

def ping(address=PING_TARGET, timeout=1000):
    """Milliseconds, or None without an answer."""
    h = _ip.IcmpCreateFile()
    if h in (None, C.c_void_p(-1).value):
        return None
    try:
        reply = C.create_string_buffer(256)
        n = _ip.IcmpSendEcho(h, struct.unpack("<I", socket.inet_aton(address))[0], b"ping", 4, None, reply, 256, timeout)
        status, ms = struct.unpack_from("<II", reply.raw, 4)
        return ms if n and status == 0 else None
    finally:
        _ip.IcmpCloseHandle(h)


def local_ip():
    """The address this computer uses to reach the internet. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect((PING_TARGET, 53))
            return s.getsockname()[0]
        except OSError:
            return None


def parse_dns(data, ident):
    """The IPv4 address or the text in the first answer, or None."""
    if len(data) < 12 or struct.unpack_from(">H", data)[0] != ident or not struct.unpack_from(">H", data, 6)[0]:
        return None
    at = 12
    while data[at]:
        at += data[at] + 1
    at += 5                                             # end of the name, type, class
    while data[at] and data[at] < 0xC0:
        at += data[at] + 1
    at += 2 if data[at] else 1
    kind, _, _, size = struct.unpack_from(">HHIH", data, at)
    body = data[at + 10:at + 10 + size]
    if kind == 1 and size == 4:
        return socket.inet_ntoa(body)
    text = body[1:1 + body[0]].decode("ascii", "replace") if kind == 16 and body else ""
    return text if re.fullmatch(r"\d+(\.\d+){3}", text) else None


def public_ip():
    """Ask a name server which address the question came from. One small packet, with nothing about this computer in it."""
    for server, name, kind, cls in (("208.67.222.222", "myip.opendns.com", 1, 1), (PING_TARGET, "whoami.cloudflare", 16, 3)):
        ident = random.randrange(1 << 16)
        ask = struct.pack(">6H", ident, 256, 1, 0, 0, 0)
        ask += b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0" + struct.pack(">2H", kind, cls)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(2)
            try:
                s.connect((server, 53))
                s.send(ask)
                found = parse_dns(s.recv(512), ident)
            except (OSError, IndexError, struct.error):
                found = None
        if found:
            return found
    return None


# ---------------------------------------------------------------- the rest

def _registry(path, name):
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            return str(winreg.QueryValueEx(key, name)[0]).strip()
    except OSError:
        return ""


def windows_name():
    path = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
    edition = {"Professional": "Pro", "Core": "Home"}.get(_registry(path, "EditionID"), _registry(path, "EditionID"))
    release = 11 if sys.getwindowsversion().build >= 22000 else 10      # the registry still says 10
    return " ".join(x for x in (f"Windows {release}", edition, _registry(path, "DisplayVersion")) if x)


def installed_ram():
    """Bytes of memory in the sockets. Windows keeps a little of it for itself."""
    kb = C.c_ulonglong()
    return kb.value * 1024 if _k32.GetPhysicallyInstalledSystemMemory(C.byref(kb)) else 0


def cpu_name():
    name = _registry(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString")
    return re.sub(r"\s+\d+-Core Processor|\((R|TM)\)|\s+CPU\b.*", "", name).strip()


class SystemSampler:
    """Fast things every time, slow things now and then. settings['online'] decides about ping and public address."""

    def __init__(self, settings):
        self.settings = settings
        self._fixed = (platform.node(), windows_name(), psutil.boot_time(), cpu_name(), installed_ram())
        self._models, self._temps, self._temps_at = {}, {}, -1e9
        self._ping, self._ping_at, self._ips, self._ips_at = None, -1e9, (None, None), -1e9
        self._smi, self._smi_at, self._has_smi = {}, -1e9, os.path.exists(r"C:\Windows\System32\nvidia-smi.exe")

    def sample(self):
        s, now = SystemSnapshot(), time.monotonic()
        s.host, s.os, s.boot, s.cpu_name, s.ram = self._fixed
        rows = read_hwinfo()
        s.hwinfo = bool(rows)
        found = from_hwinfo(rows)
        if "gpu_temp" not in found and self._has_smi:
            found = {**found, **self._nvidia(now)}
        for name in ("cpu_temp", "gpu_name", "gpu_temp", "gpu_load", "gpu_used", "gpu_total"):
            setattr(s, name, found.get(name))
        s.drives = self._drives(now, found["drive_temps"])
        self._network(s, now)
        return s

    def _nvidia(self, now):
        if now - self._smi_at > 6:
            self._smi_at = now
            try:
                self._smi = parse_smi(run(["nvidia-smi", "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total",
                                           "--format=csv,noheader,nounits"]))
            except (CommandError, IndexError):
                self._smi, self._has_smi = {}, False
        return self._smi

    def _drives(self, now, known):
        out, again = [], now - self._temps_at > 30
        if again:
            self._temps_at = now
        for letter in fixed_letters():
            try:
                use = psutil.disk_usage(letter + ":\\")
            except OSError:
                continue                                # locked or just removed
            if letter not in self._models:
                self._models[letter] = drive_model(letter), drive_spins(letter)
            if letter in known:
                self._temps[letter] = known[letter]
            elif again:
                self._temps[letter] = drive_temp(letter)
            model, spins = self._models[letter]
            out.append(Drive(letter, model, use.total, use.free, self._temps.get(letter), spins))
        return out

    def _network(self, s, now):
        s.online = self.settings["online"]
        s.local_ip = local_ip()
        if not s.online:
            return
        if now - self._ping_at > 5:
            self._ping_at, self._ping = now, ping()
        if s.local_ip != self._ips[0] or now - self._ips_at > (900 if self._ips[1] else 30):
            self._ips, self._ips_at = (s.local_ip, public_ip() if s.local_ip else None), now
        s.ping, s.public_ip = self._ping, self._ips[1]
