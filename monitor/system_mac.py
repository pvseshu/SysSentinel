"""What only a Mac can tell about the computer. Nothing here needs a password.

The temperatures of Apple chips come from the same sensors that Stats and similar apps read. Apple never documented that
door, so it is tried in a separate process first: if a new macOS closes it, the numbers are missing and the app still runs.
"""
from __future__ import annotations

import ctypes as C
import os
import plistlib
import re
import subprocess
import sys

import psutil

from . import native
from .host import MAC

PROBE = "--probe-sensors"               # app.py ends right after the trial when it gets this


def _ask(*args, timeout=5):
    try:
        return subprocess.run(args, capture_output=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return b""


def _plist(data):
    try:
        return plistlib.loads(data)
    except (plistlib.InvalidFileException, ValueError, AttributeError, IndexError):
        return {}


# ---------------------------------------------------------------- temperatures

def pick_temps(rows):
    """{cpu_temp, gpu_temp, drive_temp} from [(sensor name, degrees)]"""
    cpu, gpu, drive = [], [], []
    for name, value in rows:
        low = name.lower()
        if not 5 < value < 130:
            continue                                    # a sleeping sensor answers 0 or nonsense
        if "gpu" in low:
            gpu.append(value)
        elif "nand" in low:
            drive.append(value)
        elif re.search(r"tdie|acc mtr|soc mtr|cpu", low):
            cpu.append(value)
    mean = lambda values: sum(values) / len(values) if values else None     # noqa: E731
    return {k: v for k, v in (("cpu_temp", mean(cpu)), ("gpu_temp", mean(gpu)), ("drive_temp", max(drive, default=None))) if v is not None}


class _Thermometer:
    """The temperature sensors of an Apple chip, through IOKit's event system."""

    def __init__(self):
        self.cf = C.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        self.io = C.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
        P, L = C.c_void_p, C.c_long
        for lib, name, result, args in (
                (self.cf, "CFStringCreateWithCString", P, [P, C.c_char_p, C.c_uint32]),
                (self.cf, "CFStringGetCString", C.c_bool, [P, C.c_char_p, L, C.c_uint32]),
                (self.cf, "CFNumberCreate", P, [P, L, P]),
                (self.cf, "CFDictionaryCreate", P, [P, C.POINTER(P), C.POINTER(P), L, P, P]),
                (self.cf, "CFArrayGetCount", L, [P]), (self.cf, "CFArrayGetValueAtIndex", P, [P, L]), (self.cf, "CFRelease", None, [P]),
                (self.io, "IOHIDEventSystemClientCreate", P, [P]), (self.io, "IOHIDEventSystemClientSetMatching", C.c_int, [P, P]),
                (self.io, "IOHIDEventSystemClientCopyServices", P, [P]), (self.io, "IOHIDServiceClientCopyProperty", P, [P, P]),
                (self.io, "IOHIDServiceClientCopyEvent", P, [P, C.c_int64, C.c_int32, C.c_int64]),
                (self.io, "IOHIDEventGetFloatValue", C.c_double, [P, C.c_int32])):
            f = getattr(lib, name)
            f.restype, f.argtypes = result, args
        keys = (P * 2)(self._text("PrimaryUsagePage"), self._text("PrimaryUsage"))
        values = (P * 2)(self._number(0xFF00), self._number(5))     # Apple's own page, temperature sensors
        table = lambda n: C.addressof(C.c_char.in_dll(self.cf, n))  # noqa: E731
        match = self.cf.CFDictionaryCreate(None, keys, values, 2, table("kCFTypeDictionaryKeyCallBacks"), table("kCFTypeDictionaryValueCallBacks"))
        self.client = self.io.IOHIDEventSystemClientCreate(None)
        if not self.client or not match:
            raise OSError("no sensors")
        self.io.IOHIDEventSystemClientSetMatching(self.client, match)
        self.services = self.io.IOHIDEventSystemClientCopyServices(self.client)     # kept, so the sensors in it stay valid
        self.sensors, product = [], self._text("Product")
        for n in range(self.cf.CFArrayGetCount(self.services) if self.services else 0):
            service = self.cf.CFArrayGetValueAtIndex(self.services, n)
            name = self.io.IOHIDServiceClientCopyProperty(service, product)
            if name:
                buf = C.create_string_buffer(128)
                if self.cf.CFStringGetCString(name, buf, 128, 0x08000100):
                    self.sensors.append((buf.value.decode("utf-8", "replace"), service))
                self.cf.CFRelease(name)

    def _text(self, s):
        return self.cf.CFStringCreateWithCString(None, s.encode(), 0x08000100)      # UTF-8

    def _number(self, n):
        return self.cf.CFNumberCreate(None, 3, C.byref(C.c_int32(n)))               # a 32 bit whole number

    def read(self):
        out = []
        for name, service in self.sensors:
            event = self.io.IOHIDServiceClientCopyEvent(service, 15, 0, 0)          # 15: temperature
            if event:
                out.append((name, self.io.IOHIDEventGetFloatValue(event, 15 << 16)))
                self.cf.CFRelease(event)
        return out


def probe():
    """Runs in a process of its own. True if the sensors answer."""
    return bool(pick_temps(_Thermometer().read()))


def _safe():
    args = [sys.executable, PROBE] if getattr(sys, "frozen", False) else \
        [sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py"), PROBE]
    try:
        return subprocess.run(args, capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# ---------------------------------------------------------------- graphics

def parse_gpu(data):
    """{gpu_name, gpu_load, gpu_used} from ioreg -c IOAccelerator -a"""
    entries = _plist(data) or []
    for e in entries if isinstance(entries, list) else [entries]:
        stats = e.get("PerformanceStatistics") or {}
        load = stats.get("Device Utilization %", stats.get("GPU Activity(%)"))
        if load is not None:
            name = e.get("model", "")
            name = name.decode("utf-8", "replace") if isinstance(name, bytes) else str(name)
            return {"gpu_name": name.strip("\0 "), "gpu_load": float(load), "gpu_used": stats.get("In use system memory")}
    return {}


class Sensors:
    HINT = "Not shared by macOS", "Not shared by macOS"

    def close(self):
        pass

    def __init__(self):
        self._thermometer = None
        if MAC and _safe():
            try:
                self._thermometer = _Thermometer()
            except (OSError, AttributeError, ValueError):
                pass
        self._gpu, self._gpu_at = {}, -1e9

    def read(self, now):
        if now - self._gpu_at > 4:
            self._gpu, self._gpu_at = parse_gpu(_ask("/usr/sbin/ioreg", "-r", "-d", "1", "-c", "IOAccelerator", "-a")), now
        temps = pick_temps(self._thermometer.read()) if self._thermometer else {}
        cards = []
        if self._gpu:                                   # an Apple chip shares all memory with its graphics
            used = self._gpu["gpu_used"]
            cards = [dict(name=self._gpu["gpu_name"], load=self._gpu["gpu_load"], used=used, shared=True,
                          total=psutil.virtual_memory().total if used else None, temp=temps.get("gpu_temp"))]
        inside = temps.get("drive_temp")
        return {"cpu_temp": temps.get("cpu_temp"), "gpus": cards, "drive_temps": {"Macintosh HD": inside} if inside else {}}


# ---------------------------------------------------------------- drives

def mounts(partitions):
    """{name: folder} of the drives a person knows: the startup disk and what is under /Volumes."""
    out = {"Macintosh HD": "/"}
    for p in partitions:
        if p.mountpoint.startswith("/Volumes/") and p.device.startswith("/dev/") and "nobrowse" not in p.opts.split(","):
            out[p.mountpoint[9:]] = p.mountpoint
    return out


def is_image(info):
    """True for an opened .dmg file. macOS shows it like a drive that was plugged in."""
    return "disk image" in f"{info.get('BusProtocol', '')} {info.get('MediaName', '')}".lower()


_image = {}                             # (device, name) -> is_image, asked once for each


def fixed_letters():
    found = psutil.disk_partitions()
    there = {p.mountpoint: p.device for p in found}
    out = []
    for name, folder in mounts(found).items():
        key = there.get(folder), name
        if folder != "/" and key not in _image:
            _image[key] = is_image(_disk(name))
        if folder == "/" or not _image[key]:
            out.append(name)
    for key in [k for k in _image if there.get("/Volumes/" + k[1]) != k[0]]:
        _image.pop(key, None)
    return out


def mount(name):
    return "/" if name == "Macintosh HD" else "/Volumes/" + name


def _disk(name):
    info = _plist(_ask("/usr/sbin/diskutil", "info", "-plist", mount(name), timeout=15))
    whole = info.get("ParentWholeDisk")
    if whole and info.get("APFSPhysicalStores"):        # the real disk behind an APFS container
        store = info["APFSPhysicalStores"][0]
        store = store.get("APFSPhysicalStore", "") if isinstance(store, dict) else store
        whole = re.sub(r"s\d+$", "", store) or whole
    return {**info, **_plist(_ask("/usr/sbin/diskutil", "info", "-plist", whole, timeout=15))} if whole else info


def drive_about(name):
    """(model, kind, name). The name of a drive on a Mac is already what stands for its letter."""
    info = _disk(name)
    outside = info.get("BusProtocol") == "USB" and info.get("Internal") is not True
    kind = "USB drive" if outside else "Hard disk" if info.get("SolidState") is False else "SSD"
    return str(info.get("MediaName", "")).strip(), kind, ""


def drive_temp(name):
    return None                         # comes with the other sensors


# ---------------------------------------------------------------- the rest

def parse_ping(text):
    m = re.search(r"time[=<]([\d.]+)", text)
    return max(1, round(float(m[1]))) if m else None


def ping(address, timeout=1000):
    return parse_ping(_ask("/sbin/ping", "-n", "-c", "1", "-t", str(max(1, timeout // 1000)), address).decode("utf-8", "replace"))


def fixed():
    """(name of the system, name of the processor, installed memory)"""
    chip, system = native.about()
    return system, chip, psutil.virtual_memory().total
