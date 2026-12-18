"""What only Windows can tell about the computer: HWiNFO, processor speed, drives, ping. Graphics cards are in graphics_win.py.

Everything here is a small direct call. NVIDIA's own library is left out on purpose, because loading it costs 20 MB.
Windows offers no processor temperature to normal programs, so that one comes from HWiNFO when it is running.
"""
from __future__ import annotations

import ctypes as C
import os
import re
import socket
import string
import struct
import sys
import time
import winreg
from ctypes import wintypes as W

from . import graphics_win
from .native import ask_device
from .shell import CommandError, run

_k32 = C.WinDLL("kernel32", use_last_error=True)
_k32.GetDriveTypeW.argtypes = [W.LPCWSTR]
_k32.SetErrorMode(_k32.SetErrorMode(0) | 1)             # an empty card reader must not open a window that asks for a disk
_ip = C.WinDLL("iphlpapi")
_ip.IcmpCreateFile.restype = W.HANDLE
_ip.IcmpSendEcho.argtypes = [W.HANDLE, W.DWORD, C.c_char_p, W.WORD, C.c_void_p, C.c_void_p, W.DWORD, W.DWORD]
_ip.IcmpCloseHandle.argtypes = [W.HANDLE]

_HWINFO = r"Software\HWiNFO64\VSB"
_STALE = 30                 # seconds without an update mean HWiNFO is closed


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

_CLOUDS = re.compile(r"google drive|onedrive|dropbox|pcloud|icloud|\bbox\b|mega|proton drive|nextcloud", re.I)


def _volume(letter):
    """The name somebody gave the drive."""
    name = C.create_unicode_buffer(261)
    return name.value if _k32.GetVolumeInformationW(letter + ":\\", name, 261, None, None, None, None, 0) else ""


def has_disk(letter):
    """False for a drive that a program makes, such as Google Drive. Some of those claim to be on another disk when asked."""
    target = C.create_unicode_buffer(512)
    return not _k32.QueryDosDeviceW(letter + ":", target, 512) or bool(re.match(r"\\Device\\(Harddisk|Floppy)", target.value))


def drive_about(letter):
    """(model, kind, name)"""
    volume = _volume(letter)
    if not has_disk(letter):
        return f"{letter}:" if volume else "", "Cloud drive" if _CLOUDS.search(volume) else "Virtual drive", volume
    try:
        b = _disk_query(_disk_number(letter), 0)
        at, bus = struct.unpack_from("I", b, 16)[0], struct.unpack_from("I", b, 28)[0]
        model = b[at:b.index(b"\0", at)].decode("ascii", "replace").strip() if at else ""
    except (OSError, ValueError, struct.error):
        model, bus = "", 0
    if bus == 7 or _k32.GetDriveTypeW(letter + ":\\") == 2:
        return model or volume, "USB drive", ""
    return model, "Hard disk" if drive_spins(letter) else "SSD", ""


def _disk_number(letter):
    return struct.unpack_from("III", ask_device(rf"\\.\{letter}:", 0x2D1080, b"", 12))[1]


def _disk_query(number, prop):
    return ask_device(rf"\\.\PhysicalDrive{number}", 0x2D1400, struct.pack("III", prop, 0, 0), 1024)


def drive_spins(letter):
    """True for a hard disk, False for an SSD."""
    try:
        return bool(_disk_query(_disk_number(letter), 7)[8])
    except (OSError, IndexError, struct.error):
        return False


def drive_temp(letter):
    if not has_disk(letter):
        return None
    try:
        b = _disk_query(_disk_number(letter), 52)
        value = struct.unpack_from("h", b, 26)[0] if struct.unpack_from("H", b, 12)[0] else 0
        return value if 0 < value < 130 else None
    except (OSError, struct.error):
        return None


def fixed_letters():
    """Drives inside the computer and those plugged in, without the network and discs."""
    mask = _k32.GetLogicalDrives()
    return [c for n, c in enumerate(string.ascii_uppercase) if mask >> n & 1 and _k32.GetDriveTypeW(c + ":\\") in (2, 3)]


def mount(letter):
    return letter + ":\\"


# ---------------------------------------------------------------- network

def ping(address, timeout=1000):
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


def fixed():
    """(name of the system, name of the processor, memory in the sockets)"""
    return windows_name(), cpu_name(), installed_ram()


class _Speed:
    """The speed of the processor right now, as in Task Manager."""

    def __init__(self):
        self._pdh, self._query, self._counters = C.WinDLL("pdh"), C.c_void_p(), []
        self._pdh.PdhOpenQueryW(None, None, C.byref(self._query))
        for name in ("% Processor Performance", "Processor Frequency"):
            counter = C.c_void_p()
            self._pdh.PdhAddEnglishCounterW(self._query, "\\Processor Information(_Total)\\" + name, None, C.byref(counter))
            self._counters.append(counter)
        self._pdh.PdhCollectQueryData(self._query)

    def read(self):
        """GHz, or None."""
        if self._pdh.PdhCollectQueryData(self._query):
            return None
        out = 1.0
        for counter in self._counters:
            value = (C.c_double * 2)()                  # a status, then the number
            if self._pdh.PdhGetFormattedCounterValue(counter, 0x8200, None, value):     # a double, also above 100 percent
                return None
            out *= value[1]
        return out / 1e5 or None

    def close(self):
        self._pdh.PdhCloseQuery(self._query)


class Sensors:
    """Processor temperature from HWiNFO if it runs. Graphics cards from Windows; HWiNFO or nvidia-smi if it does not know a temperature."""

    HINT = "Start HWiNFO to see this", "Not reported"

    def __init__(self):
        self._smi, self._smi_at, self._has_smi = {}, -1e9, os.path.exists(r"C:\Windows\System32\nvidia-smi.exe")
        self._cards, self._cards_at, self._speed = None, -1e9, _Speed()

    def close(self):
        self._speed.close()
        if self._cards:
            self._cards.close()

    def read(self, now):
        rows = read_hwinfo()
        found = from_hwinfo(rows)
        if now - self._cards_at > 300:                  # a card can come and go: a laptop in its dock, a new driver
            if self._cards:
                self._cards.close()
            self._cards, self._cards_at = graphics_win.Cards(), now
            self._cards.read()
        gpus = self._cards.read()
        for g in gpus:
            if g["temp"] is None and (g["name"].startswith(("GeForce", "RTX", "Quadro", "Tesla")) or g["name"] == found.get("gpu_name")):
                if "gpu_temp" not in found and self._has_smi:
                    found.update(self._nvidia(now))
                if found.get("gpu_name") == g["name"]:
                    g["temp"] = found.get("gpu_temp")
        return {"cpu_temp": found.get("cpu_temp"), "drive_temps": found["drive_temps"], "gpus": gpus, "cpu_ghz": self._speed.read(),
                "hwinfo": bool(rows)}

    def _nvidia(self, now):
        if now - self._smi_at > 6:
            self._smi_at = now
            try:
                self._smi = parse_smi(run(["nvidia-smi", "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total",
                                           "--format=csv,noheader,nounits"]))
            except (CommandError, IndexError):
                self._smi, self._has_smi = {}, False
        return self._smi
