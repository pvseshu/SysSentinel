"""Makes everything a little smaller on a screen that is too small for the window. Has to run before Qt starts."""
from __future__ import annotations

import ctypes as C
import os

from monitor.host import MAC

NEEDS = 1240, 800
FRAME = 40                              # the title bar


def factor(width, height):
    """1.0 if the window fits into this many points, else how much smaller it has to be."""
    return max(0.6, min(1.0, width / NEEDS[0], (height - FRAME) / NEEDS[1]))


def _room():
    """Free space of the main screen in points, without the taskbar, or the menu bar and the Dock."""
    if MAC:
        class Rect(C.Structure):
            _fields_ = [(n, C.c_double) for n in ("x", "y", "w", "h")]
        cg = C.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cg.CGMainDisplayID.restype, cg.CGDisplayBounds.restype, cg.CGDisplayBounds.argtypes = C.c_uint32, Rect, [C.c_uint32]
        r = cg.CGDisplayBounds(cg.CGMainDisplayID())
        return r.w, r.h - 33            # the window may reach behind the Dock
    from ctypes import wintypes as W
    u = C.windll.user32
    u.SetProcessDpiAwarenessContext.argtypes = [C.c_void_p]
    u.SetProcessDpiAwarenessContext(C.c_void_p(-4))     # what Qt sets as well, only earlier
    r = W.RECT()
    u.SystemParametersInfoW(0x30, 0, C.byref(r), 0)     # the desktop without the taskbar
    scale = u.GetDpiForSystem() / 96
    return (r.right - r.left) / scale, (r.bottom - r.top) / scale


def fit():
    try:
        f = factor(*_room())
    except (OSError, AttributeError, ZeroDivisionError):
        return
    if f < 1 and "QT_SCALE_FACTOR" not in os.environ:
        os.environ["QT_SCALE_FACTOR"] = f"{f:.3f}"
