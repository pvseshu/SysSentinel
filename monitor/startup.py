"""Start with the computer: one entry of this user in the registry, or a small file on a Mac. No administrator needed."""
from __future__ import annotations

import os
import plistlib
import sys
from pathlib import Path

from .host import MAC

QUIET = "--quiet"                       # start without opening the window
NAME = "SysSentinel"
KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AGENT = Path.home() / "Library" / "LaunchAgents" / "io.github.pvseshu.syssentinel.plist"


def command():
    if getattr(sys, "frozen", False):
        return [sys.executable, QUIET]
    python = Path(sys.executable)
    quiet = python.with_name("pythonw.exe")
    return [str(quiet if quiet.exists() else python), str(Path(__file__).resolve().parent.parent / "app.py"), QUIET]


def settled():
    """False while a Mac runs the app from the disk image or a hidden copy of it, which is gone after a restart."""
    return not MAC or not sys.executable.startswith(("/Volumes/", "/private/var/folders/"))


def _read():
    """The command that is stored now, or None."""
    if MAC:
        try:
            return plistlib.loads(AGENT.read_bytes()).get("ProgramArguments")
        except (OSError, ValueError, plistlib.InvalidFileException):
            return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as k:
            return winreg.QueryValueEx(k, NAME)[0]
    except OSError:
        return None


def _wanted():
    return command() if MAC else " ".join(f'"{part}"' if part != QUIET else part for part in command())


def enabled():
    return _read() is not None


def enable(on):
    """True if it worked."""
    try:
        if MAC:
            if on:
                AGENT.parent.mkdir(parents=True, exist_ok=True)
                AGENT.write_bytes(plistlib.dumps({"Label": AGENT.stem, "ProgramArguments": _wanted(), "RunAtLoad": True,
                                                  "ProcessType": "Interactive"}))
            elif AGENT.exists():
                AGENT.unlink()
            return True
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as k:
            if on:
                winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, _wanted())
            elif enabled():
                winreg.DeleteValue(k, NAME)
        return True
    except OSError:
        return False


def follow():
    """The program was moved to another folder: correct the entry. Running from source never changes it."""
    if getattr(sys, "frozen", False) and os.path.isabs(sys.executable) and settled() and _read() not in (None, _wanted()):
        enable(True)
