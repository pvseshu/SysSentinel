"""Readings about the computer itself: temperatures, graphics card, drives, ping and addresses.

The parts that only one system can tell are in system_win.py and system_mac.py, which offer the same functions.
"""
from __future__ import annotations

import platform
import random
import re
import socket
import struct
import time

import psutil

from .host import MAC

if MAC:
    from .system_mac import *           # noqa: F401,F403
    from .system_mac import Sensors, drive_about, drive_temp, fixed, fixed_letters, mount, ping
else:
    from .system_win import *           # noqa: F401,F403
    from .system_win import Sensors, drive_about, drive_temp, fixed, fixed_letters, mount, ping

PING_TARGET = "1.1.1.1"


class SystemSnapshot:
    __slots__ = ("host", "model", "os", "boot", "cpu_name", "cpu_temp", "cpu_ghz", "cores", "gpus",
                 "ram", "drives", "ping", "local_ip", "public_ip", "online", "hwinfo")

    def __init__(self):
        for name in self.__slots__:
            setattr(self, name, None)
        self.drives, self.gpus = [], []

    gpu_name = property(lambda self: self.gpus[0].name if self.gpus else None)          # the strongest card
    gpu_temp = property(lambda self: self.gpus[0].temp if self.gpus else None)
    gpu_load = property(lambda self: self.gpus[0].load if self.gpus else None)


class Gpu:
    """A graphics card. shared: it has no memory of its own and borrows from the computer. None: not known."""
    __slots__ = ("name", "load", "used", "total", "shared", "temp")

    def __init__(self, name, load=None, used=None, total=None, shared=False, temp=None):
        self.name, self.load, self.used, self.total, self.shared, self.temp = name, load, used, total, shared, temp


SSD, HDD, USB, CLOUD, VIRTUAL = "SSD", "Hard disk", "USB drive", "Cloud drive", "Virtual drive"


class Drive:
    """kind is one of the five above. name: what the drive calls itself, if that says more than its letter."""
    __slots__ = ("letter", "model", "total", "free", "temp", "kind", "name")

    def __init__(self, letter, model="", total=0, free=0, temp=None, kind=SSD, name=""):
        self.letter, self.model, self.total, self.free = letter, model, total, free
        self.temp, self.kind, self.name = temp, kind, name

    @property
    def spins(self):
        return self.kind == HDD

    @property
    def label(self):
        return (self.letter + ":" if len(self.letter) == 1 else self.letter) if not self.name else self.name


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


class SystemSampler:
    """Fast things every time, slow things now and then. settings['online'] decides about ping and public address."""

    def __init__(self, settings):
        self.settings = settings
        system, processor, ram = fixed()
        host, self._model = platform.node().removesuffix(".local"), None
        if MAC:                                         # "Seshu's MacBook Air" and "MacBook Air", not "seshus-air.lan"
            from .native_mac import names
            nice, self._model = names()
            host = nice or host.split(".")[0]
        self._fixed = host, system, psutil.boot_time(), processor, ram
        self._cores = psutil.cpu_count(logical=False)
        self._sensors = Sensors()
        self._about, self._temps, self._temps_at = {}, {}, -1e9
        self._ping, self._ping_at, self._ips, self._ips_at = None, -1e9, (None, None), -1e9

    def sample(self):
        s, now = SystemSnapshot(), time.monotonic()
        s.host, s.os, s.boot, s.cpu_name, s.ram = self._fixed
        s.model = self._model
        found = self._sensors.read(now)
        s.hwinfo = found.get("hwinfo", False)
        s.cpu_temp, s.cpu_ghz, s.cores = found.get("cpu_temp"), found.get("cpu_ghz"), self._cores
        s.gpus = [Gpu(**g) for g in found.get("gpus", ())]
        s.drives = self._drives(now, found.get("drive_temps", {}))
        self._network(s, now)
        return s

    def _drives(self, now, known):
        out, again = [], now - self._temps_at > 30
        if again:
            self._temps_at = now
        letters = fixed_letters()
        for letter in [k for k in self._about if k not in letters]:     # unplugged: the next one with this letter can be another
            del self._about[letter]
            self._temps.pop(letter, None)
        for letter in letters:
            try:
                use = psutil.disk_usage(mount(letter))
            except OSError:
                continue                                # locked or just removed
            if letter not in self._about:
                self._about[letter] = drive_about(letter)
                self._temps[letter] = drive_temp(letter)
            if letter in known:
                self._temps[letter] = known[letter]
            elif again:
                self._temps[letter] = drive_temp(letter)
            model, kind, name = self._about[letter]
            out.append(Drive(letter, model, use.total, use.free, self._temps.get(letter), kind, name))
        return out

    def close(self):
        self._sensors.close()

    def _network(self, s, now):
        s.online = self.settings["online"]
        s.local_ip = local_ip()
        if not s.online:
            return
        if now - self._ping_at > 5:
            self._ping_at, self._ping = now, ping(PING_TARGET)
        if s.local_ip != self._ips[0] or now - self._ips_at > (900 if self._ips[1] else 30):
            self._ips, self._ips_at = (s.local_ip, public_ip() if s.local_ip else None), now
        s.ping, s.public_ip = self._ping, self._ips[1]
