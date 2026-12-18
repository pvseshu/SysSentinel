"""Small ctypes layer over Windows.

NtQuerySystemInformation returns every process in one call (about 10 ms for 500 processes, no admin
needed). Asking psutil for the same fields opens each process separately and takes almost 2 seconds.
"""
from __future__ import annotations

import ctypes as C
import os
import socket
import struct
from ctypes import wintypes as W

import psutil

_nt = C.WinDLL("ntdll")
_k32 = C.WinDLL("kernel32", use_last_error=True)
_ver = C.WinDLL("version")

_LL, _SZ = C.c_longlong, C.c_size_t


class _USTR(C.Structure):
    _fields_ = [("Length", W.USHORT), ("MaximumLength", W.USHORT), ("Buffer", C.c_void_p)]


class _SPI(C.Structure):
    _fields_ = [
        ("Next", W.ULONG), ("Threads", W.ULONG), ("PrivateWS", _LL), ("HardFaults", W.ULONG),
        ("ThreadsHigh", W.ULONG), ("Cycles", C.c_ulonglong), ("Create", _LL), ("User", _LL), ("Kernel", _LL),
        ("Name", _USTR), ("BasePriority", W.LONG), ("Pid", C.c_void_p), ("PPid", C.c_void_p),
        ("Handles", W.ULONG), ("Session", W.ULONG), ("DirBase", _SZ), ("PeakVirtual", _SZ), ("Virtual", _SZ),
        ("PageFaults", W.ULONG), ("PeakWS", _SZ), ("WS", _SZ), ("_q1", _SZ), ("_q2", _SZ), ("_q3", _SZ),
        ("_q4", _SZ), ("Pagefile", _SZ), ("PeakPagefile", _SZ), ("PrivateBytes", _SZ),
        ("ReadOps", _LL), ("WriteOps", _LL), ("OtherOps", _LL),
        ("ReadBytes", _LL), ("WriteBytes", _LL), ("OtherBytes", _LL),
    ]


_nt.NtQuerySystemInformation.argtypes = [W.ULONG, C.c_void_p, W.ULONG, C.POINTER(W.ULONG)]
_nt.NtQuerySystemInformation.restype = C.c_ulong
_k32.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
_k32.OpenProcess.restype = W.HANDLE
_k32.CloseHandle.argtypes = [W.HANDLE]
_k32.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, C.c_void_p, W.DWORD, W.DWORD, W.HANDLE]
_k32.CreateFileW.restype = W.HANDLE
_k32.DeviceIoControl.argtypes = [W.HANDLE, W.DWORD, C.c_void_p, W.DWORD, C.c_void_p, W.DWORD, C.POINTER(W.DWORD), C.c_void_p]
_ver.GetFileVersionInfoSizeW.argtypes = [W.LPCWSTR, C.c_void_p]
_ver.GetFileVersionInfoW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, C.c_void_p]
_ver.VerQueryValueW.argtypes = [C.c_void_p, W.LPCWSTR, C.POINTER(C.c_void_p), C.POINTER(W.UINT)]

PORTS_EVERY = 6
# Network adapters whose traffic is already counted by the real card underneath.
VIRTUAL_NICS = ("vethernet", "loopback", "tailscale", "wireguard", "openvpn", "zerotier", "docker")
_EPOCH = 116444736000000000
_SIZE_MISMATCH = 0xC0000004
_buf = C.create_string_buffer(1 << 20)


def processes():
    """[(pid, ppid, name, created, cpu_seconds, private_ws, read_bytes, write_bytes, threads, priority, session)]"""
    global _buf
    need = W.ULONG()
    while True:
        status = _nt.NtQuerySystemInformation(5, _buf, len(_buf), C.byref(need))
        if status == 0:
            break
        if status != _SIZE_MISMATCH:
            raise OSError(f"NtQuerySystemInformation failed: 0x{status:08X}")
        _buf = C.create_string_buffer(need.value + (256 << 10))
    out, offset, base = [], 0, C.addressof(_buf)
    while True:
        s = _SPI.from_address(base + offset)
        pid = s.Pid or 0
        if pid:
            name = C.wstring_at(s.Name.Buffer, s.Name.Length // 2) if s.Name.Buffer else "?"
            out.append((pid, s.PPid or 0, name, (s.Create - _EPOCH) / 1e7 if s.Create else 0.0,
                        (s.User + s.Kernel) / 1e7, s.PrivateWS, s.ReadBytes, s.WriteBytes,
                        s.Threads, s.BasePriority, s.Session))
        if not s.Next:
            return out
        offset += s.Next


def ask_device(path, code, question, size):
    """DeviceIoControl for questions that need no rights at all."""
    h = _k32.CreateFileW(path, 0, 3, None, 3, 0, None)
    if h in (None, C.c_void_p(-1).value):
        raise C.WinError(C.get_last_error())
    try:
        out, got = C.create_string_buffer(size), W.DWORD()
        if not _k32.DeviceIoControl(h, code, question, len(question), out, size, C.byref(got), None):
            raise C.WinError(C.get_last_error())
        return out.raw[:got.value]
    finally:
        _k32.CloseHandle(h)


def disk_idle():
    """{disk number: (idle time, clock)}: compare two readings to see how busy each disk was."""
    out = {}
    for n in range(16):
        try:
            b = ask_device(rf"\\.\PhysicalDrive{n}", 0x70020, b"", 88)       # IOCTL_DISK_PERFORMANCE
            out[n] = struct.unpack_from("<q", b, 32)[0], struct.unpack_from("<q", b, 56)[0]
        except FileNotFoundError:
            if n > 3:
                break                                   # numbers can have gaps, but not long ones
        except (OSError, struct.error):
            continue
    return out


def is_admin() -> bool:
    try:
        return bool(C.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


def can_control(pid: int) -> bool:
    """True if this user may stop the process and change its priority (nothing is changed here)."""
    handle = _k32.OpenProcess(0x0001 | 0x0200, False, pid)  # TERMINATE | SET_INFORMATION
    if not handle:
        return False
    _k32.CloseHandle(handle)
    return True


def file_description(path: str) -> str:
    """The 'Google Chrome' behind chrome.exe, or an empty string."""
    size = _ver.GetFileVersionInfoSizeW(path, None)
    if not size:
        return ""
    data = C.create_string_buffer(size)
    if not _ver.GetFileVersionInfoW(path, 0, size, data):
        return ""
    ptr, length = C.c_void_p(), W.UINT()
    if not _ver.VerQueryValueW(data, "\\VarFileInfo\\Translation", C.byref(ptr), C.byref(length)) or length.value < 4:
        return ""
    lang, page = C.cast(ptr, C.POINTER(W.WORD))[0], C.cast(ptr, C.POINTER(W.WORD))[1]
    key = f"\\StringFileInfo\\{lang:04x}{page:04x}\\FileDescription"
    if not _ver.VerQueryValueW(data, key, C.byref(ptr), C.byref(length)) or not length.value:
        return ""
    return C.wstring_at(ptr.value).strip()


class _TrayMessage(C.Structure):
    """NOTIFYICONDATAW"""
    _fields_ = [("cbSize", W.DWORD), ("hWnd", W.HWND), ("uID", W.UINT), ("uFlags", W.UINT),
                ("uCallbackMessage", W.UINT), ("hIcon", W.HANDLE), ("szTip", W.WCHAR * 128),
                ("dwState", W.DWORD), ("dwStateMask", W.DWORD), ("szInfo", W.WCHAR * 256),
                ("uVersion", W.UINT), ("szInfoTitle", W.WCHAR * 64), ("dwInfoFlags", W.DWORD),
                ("guidItem", C.c_byte * 16), ("hBalloonIcon", W.HANDLE)]


def silent_message(title, text):
    """A warning from our tray icon without the Windows sound, which Qt can't leave out. False if it was not possible."""
    user, shell = C.WinDLL("user32"), C.WinDLL("shell32")
    user.FindWindowExW.argtypes = [W.HWND, W.HWND, W.LPCWSTR, W.LPCWSTR]
    user.FindWindowExW.restype = W.HWND
    user.GetWindowThreadProcessId.argtypes = [W.HWND, C.POINTER(W.DWORD)]
    shell.Shell_NotifyIconW.argtypes = [W.DWORD, C.POINTER(_TrayMessage)]
    hwnd, pid = None, W.DWORD()
    while hwnd := user.FindWindowExW(None, hwnd, None, "QTrayIconMessageWindow"):
        user.GetWindowThreadProcessId(hwnd, C.byref(pid))
        if pid.value == os.getpid():
            # NIM_MODIFY with NIF_INFO; NIIF_WARNING and NIIF_NOSOUND. Qt numbers its icon 0.
            data = _TrayMessage(cbSize=C.sizeof(_TrayMessage), hWnd=hwnd, uID=0, uFlags=0x10, szInfo=text[:255],
                                szInfoTitle=title[:63], dwInfoFlags=0x02 | 0x10)
            return bool(shell.Shell_NotifyIconW(1, C.byref(data)))
    return False


def path_of(pid):
    return ""                           # psutil knows it, or nobody does


def group(name, path):
    """Processes with the same answer become one row."""
    return name


def icon_file(path):
    return path if ":\\" in path else ""                # System, vmmemWSL and others have no file


def listeners():
    """[(family, address, port, pid)]"""
    return [(c.family, c.laddr.ip, c.laddr.port, c.pid) for c in psutil.net_connections("inet")
            if c.type == socket.SOCK_STREAM and c.status == psutil.CONN_LISTEN and c.pid]


def bad_moment():
    """True while a game, a full-screen video or a presentation is running, or the screen is locked."""
    state = C.c_int(5)
    try:
        C.windll.shell32.SHQueryUserNotificationState(C.byref(state))
    except (OSError, AttributeError):
        return False
    return state.value in (1, 2, 3, 4)
