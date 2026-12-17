"""One copy at a time. Opening the app again shows the one that runs; a newer build takes the place of an older one."""
from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from ctypes import wintypes as W

NAME = "Local\\" + os.environ.get("SYSSENTINEL_NAME", "SysSentinel")        # the checks use another name
WAIT = "--wait"                         # started by the old copy, which is about to end
_k = ctypes.WinDLL("kernel32", use_last_error=True)
_k.CreateMutexW.restype = _k.CreateEventW.restype = _k.OpenEventW.restype = W.HANDLE
_k.CreateMutexW.argtypes = [W.LPVOID, W.BOOL, W.LPCWSTR]
_k.CreateEventW.argtypes = [W.LPVOID, W.BOOL, W.BOOL, W.LPCWSTR]
_k.OpenEventW.argtypes = [W.DWORD, W.BOOL, W.LPCWSTR]
_k.SetEvent.argtypes = _k.CloseHandle.argtypes = [W.HANDLE]
_k.WaitForMultipleObjects.argtypes = [W.DWORD, ctypes.POINTER(W.HANDLE), W.BOOL, W.DWORD]
_held = []                              # handles and objects that live as long as the app


def _build():
    """The same for every start of one build, also after its file was renamed."""
    if not getattr(sys, "frozen", False):
        return "source"
    info = os.stat(sys.executable)
    return f"{info.st_size}.{info.st_mtime_ns}"


def _signal(name):
    handle = _k.OpenEventW(0x0002, False, name)         # EVENT_MODIFY_STATE
    if handle:
        _k.SetEvent(handle)
        _k.CloseHandle(handle)
    return bool(handle)


def _take():
    handle = _k.CreateMutexW(None, False, NAME)
    if handle and ctypes.get_last_error() != 183:       # ERROR_ALREADY_EXISTS
        _held.append(handle)
        return True
    if handle:
        _k.CloseHandle(handle)
    return False


def claim(args=()):
    """False if this start should end, because the running copy was shown instead."""
    if _take():
        return True
    ctypes.windll.user32.AllowSetForegroundWindow(-1)
    if WAIT not in args and _signal(f"{NAME}.show.{_build()}"):
        return False
    _signal(NAME + ".quit")
    end = time.time() + 8
    while time.time() < end:
        if _take():
            break
        time.sleep(0.1)
    return True


def listen(show, leave):
    """Call show or leave, on the window's thread, when another start asks for it. Costs nothing while waiting."""
    from PySide6.QtCore import QObject, Signal

    class Call(QObject):
        asked = Signal(int)

    events = (W.HANDLE * 2)(*(_k.CreateEventW(None, False, False, n) for n in (f"{NAME}.show.{_build()}", NAME + ".quit")))
    call = Call()
    call.asked.connect(lambda n: (show, leave)[n]())

    def wait():
        while (n := _k.WaitForMultipleObjects(2, events, False, 0xFFFFFFFF)) in (0, 1):
            call.asked.emit(n)

    _held.extend((events, call))
    threading.Thread(target=wait, daemon=True).start()
