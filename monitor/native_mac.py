"""Small layer over macOS. The same functions as native_win.py.

`ps` may read the processor time and memory of every process, which a normal program may not. For the user's own
processes the system library adds what Activity Monitor calls "Memory", and the bytes read and written.
"""
from __future__ import annotations

import ctypes as C
import json
import os
import plistlib
import re
import subprocess

import psutil

try:
    _lib = C.CDLL("/usr/lib/libproc.dylib")             # not a real file on new systems, but it loads
except OSError:
    _lib = None

PORTS_EVERY = 30                        # seconds: asking for open ports starts a program here
VIRTUAL_NICS = ("lo", "utun", "bridge", "awdl", "llw", "gif", "stf", "anpi", "ap", "vmenet", "feth", "vnic")
VMS = ("com.apple.virtualization.virtualmachine", "com.docker.virtualization", "com.docker.hyperkit", "com.docker.krun")
_ENV = dict(os.environ, LC_ALL="C")     # numbers with a point, whatever language the Mac speaks
_born = {}                              # pid -> (path, start time)
_paths = {}                             # pid -> program file


def seconds(text):
    """The TIME column of ps: 12:34.56, 1:02:03 or 2-03:04:05."""
    days, _, rest = text.rpartition("-")
    total = 0.0
    for part in rest.split(":"):
        total = total * 60 + float(part)
    return total + int(days or 0) * 86400


def parse_ps(text):
    """[(pid, ppid, user, nice, resident bytes, cpu seconds, path)]"""
    out = []
    for line in text.splitlines():
        f = line.split(None, 6)
        if len(f) == 7 and f[0].isdigit():
            try:
                out.append((int(f[0]), int(f[1]), f[2], int(f[3]) if f[3].lstrip("-").isdigit() else 0, int(f[4]) * 1024,
                            seconds(f[5]), f[6]))
            except ValueError:
                continue
    return out


def _usage(pid):
    """(memory, bytes read, bytes written) of one of the user's own processes, or None."""
    if not _lib:
        return None
    buf = (C.c_uint64 * 20)()                           # rusage_info_v2: a 16 byte id, then 18 numbers
    if _lib.proc_pid_rusage(C.c_int(pid), C.c_int(2), C.byref(buf)):
        return None
    return buf[2 + 7], buf[2 + 16], buf[2 + 17]


def _threads(pid):
    if not _lib:
        return 0
    buf = C.create_string_buffer(96)                    # proc_taskinfo
    got = _lib.proc_pidinfo(C.c_int(pid), C.c_int(4), C.c_uint64(0), buf, C.c_int(96))
    return int.from_bytes(buf.raw[84:88], "little") if got == 96 else 0


def _start(pid, path):
    known = _born.get(pid)
    if not known or known[0] != path:
        try:
            known = path, psutil.Process(pid).create_time()
        except (psutil.Error, OSError):
            known = path, 0.0
        _born[pid] = known
    return known[1]


def parse_vm_stat(text):
    """(memory of the apps, of macOS itself, compressed) in bytes, as Activity Monitor adds them up, or None."""
    page = re.search(r"page size of (\d+)", text)
    n = {k.strip('" '): int(v) for k, v in re.findall(r"^(.+?):\s+(\d+)\.?\s*$", text, re.M)}
    try:
        page = int(page[1])
        return (max(0, n["Anonymous pages"] - n["Pages purgeable"]) * page, n["Pages wired down"] * page,
                n["Pages occupied by compressor"] * page)
    except (KeyError, TypeError):
        return None


def memory():
    try:
        return parse_vm_stat(subprocess.run(["/usr/bin/vm_stat"], capture_output=True, env=_ENV, timeout=5).stdout.decode("utf-8", "replace"))
    except (OSError, subprocess.SubprocessError):
        return None


def pressure():
    """What macOS itself says about its memory: 0 fine, 1 getting tight, 2 critical, None if it does not answer.

    A Mac fills its memory on purpose, so the percentage alone says little.
    """
    value, length = C.c_int(0), C.c_size_t(4)
    try:
        if C.CDLL("/usr/lib/libSystem.B.dylib").sysctlbyname(b"kern.memorystatus_vm_pressure_level", C.byref(value), C.byref(length), None, C.c_size_t(0)):
            return None
    except (OSError, AttributeError):
        return None
    return {1: 0, 2: 1, 4: 2}.get(value.value)


def float_everywhere(view):
    """Shows the window of a Qt view on every Space and next to full-screen apps, and leaves it out of Command-Tab. Its
    level stays the one Qt gave it: moving it down to the desktop hid it. Qt has no flag for this. False if it did not work."""
    try:
        objc = C.CDLL("/usr/lib/libobjc.A.dylib")
        objc.sel_registerName.restype, objc.sel_registerName.argtypes = C.c_void_p, [C.c_char_p]
        address = C.cast(objc.objc_msgSend, C.c_void_p).value

        def send(target, name, result=C.c_void_p, *args):
            call = C.CFUNCTYPE(result, C.c_void_p, C.c_void_p, *(type(a) for a in args))(address)
            return call(target, objc.sel_registerName(name), *args)
        window = send(C.c_void_p(int(view)), b"window")
        if not window:
            return False
        window = C.c_void_p(window)
        send(window, b"setCollectionBehavior:", None, C.c_ulong(1 | 64 | 256))     # all Spaces, not in Command-Tab, full screen
        send(window, b"setHidesOnDeactivate:", None, C.c_bool(False))
        return True
    except (OSError, AttributeError, ValueError):
        return False


def processes():
    """[(pid, ppid, name, created, cpu_seconds, memory, read_bytes, write_bytes, threads, nice, session)]"""
    text = subprocess.run(["/bin/ps", "-axww", "-o", "pid=,ppid=,user=,nice=,rss=,time=,comm="], capture_output=True, env=_ENV,
                          timeout=10).stdout.decode("utf-8", "replace")
    out, alive = [], set()
    for pid, ppid, _, nice, rss, cpu, path in parse_ps(text):
        if not pid or os.path.basename(path) == "ps" and ppid == os.getpid():
            continue
        alive.add(pid)
        _paths[pid] = path
        mem, rd, wr = _usage(pid) or (rss, 0, 0)
        out.append((pid, ppid, os.path.basename(path.rstrip("/")) or path, _start(pid, path), cpu, mem, rd, wr, _threads(pid), nice, 0))
    for known in (_born, _paths):
        for pid in [p for p in known if p not in alive]:
            del known[pid]
    return out


def path_of(pid):
    path = _paths.get(pid, "")
    return path if path.startswith("/") else ""


def bundle(path):
    """The app a program belongs to: /Applications/Google Chrome.app for each of its many helpers."""
    at = path.find(".app/")
    return path[:at + 4] if at > 0 else ""


def group(name, path):
    """Processes with the same answer become one row."""
    app = bundle(path)
    return os.path.basename(app)[:-4] if app else name


def file_description(path):
    app = bundle(path)
    return os.path.basename(app)[:-4] if app else ""


def icon_file(path):
    return bundle(path)


def disk_idle():
    return {}                           # macOS does not tell how long a disk was resting


def parse_lsof(text):
    """[(family, address, port, pid)] from lsof -F ptn"""
    out, pid, family = [], 0, "IPv4"
    for line in text.splitlines():
        if line[:1] == "p":
            pid = int(line[1:])
        elif line[:1] == "t":
            family = line[1:]
        elif line[:1] == "n":
            address, _, port = line[1:].rpartition(":")
            if port.isdigit():
                address = address.strip("[]")
                out.append((family, {"*": "0.0.0.0" if family == "IPv4" else "::"}.get(address, address), int(port), pid))
    return out


def listeners():
    got = subprocess.run(["/usr/sbin/lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-Fptn"], capture_output=True, env=_ENV, timeout=10)
    return parse_lsof(got.stdout.decode("utf-8", "replace"))


def is_admin():
    return os.geteuid() == 0


def can_control(pid):
    """True if this user may stop the process (nothing is changed here)."""
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def silent_message(title, text):
    return False                        # the normal notification is used


def screen_locked(data):
    """data: the answer of ioreg about the root entry."""
    try:
        users = plistlib.loads(data).get("IOConsoleUsers", [])
    except (plistlib.InvalidFileException, ValueError, AttributeError):
        return False
    return any(u.get("CGSSessionScreenIsLocked") for u in users)


def bad_moment():
    """True while the screen is locked."""
    try:
        return screen_locked(subprocess.run(["/usr/sbin/ioreg", "-n", "Root", "-d1", "-a"], capture_output=True, timeout=5).stdout)
    except (OSError, subprocess.SubprocessError):
        return False


def _say(*args, timeout=5):
    try:
        return subprocess.run(args, capture_output=True, timeout=timeout).stdout.decode("utf-8", "replace").strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def parse_hardware(text):
    """The kind of Mac, as 'MacBook Air', from `system_profiler SPHardwareDataType -json`. '' if not there."""
    try:
        return str(json.loads(text)["SPHardwareDataType"][0].get("machine_name", "")).strip()
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return ""


def names():
    """(the name its owner gave this Mac, as in System Settings > General > About; the kind of Mac). '' if not known."""
    return _say("/usr/sbin/scutil", "--get", "ComputerName"), parse_hardware(_say("/usr/sbin/system_profiler", "SPHardwareDataType",
                                                                                     "-json", timeout=8))


def about():
    """(name of the processor, name of the system)"""
    ask = _say
    chip = re.sub(r"\((R|TM)\)|\s+CPU\b.*", "", ask("/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"))
    return chip.strip(), " ".join(("macOS", ask("/usr/bin/sw_vers", "-productVersion"))).strip()
