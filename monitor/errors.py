"""Writes down what went wrong in logs/errors.log. The file stays small, and the same error is written once per run."""
from __future__ import annotations

import faulthandler
import getpass
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path

from .about import VERSION
from .config import folder

LIMIT = 200_000                         # bytes per file
_seen = set()
_crash = None                           # stays open: a crash leaves no time to open a file


def _path():
    return folder("logs") / "errors.log"


def note(text):
    """Never raises, because it runs when something is already wrong."""
    try:
        if text in _seen or len(_seen) >= 50:
            return
        _seen.add(text)
        path = _path()
        if path.exists() and path.stat().st_size > LIMIT:
            path.write_bytes(path.read_bytes()[-LIMIT // 2:])
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {VERSION}\n{text.rstrip()}\n\n")
    except Exception:
        pass


def _caught(kind, value, trace):
    note("".join(traceback.format_exception(kind, value, trace)))


def start():
    global _crash
    previous = sys.excepthook

    def hook(kind, value, trace):
        _caught(kind, value, trace)
        if sys.stderr:
            previous(kind, value, trace)
    sys.excepthook = hook
    threading.excepthook = lambda a: _caught(a.exc_type, a.exc_value, a.exc_traceback)
    try:
        _crash = open(folder("logs") / "crash.log", "a", encoding="utf-8")
        trim()
        faulthandler.enable(_crash)     # writes where each thread was when Windows or macOS ends the app
    except (OSError, RuntimeError):
        pass


def flush():
    for f in (_crash, sys.stdout, sys.stderr):
        try:
            f and f.flush()
        except (OSError, ValueError):
            pass


def trim():
    """Some harmless events inside Windows are written to the crash file as well, so it is emptied when it gets large."""
    if _crash and Path(_crash.name).stat().st_size > LIMIT:
        _crash.truncate(0)


def last(size=3000):
    """The end of both files, without the name of the user."""
    text = ""
    for name in ("errors.log", "crash.log"):
        try:
            text += (folder("logs") / name).read_text("utf-8", "replace")[-size:].strip() + "\n"
        except OSError:
            pass
    return private(text.strip())


def private(text):
    home = str(Path.home())
    for word in {home, home.replace("\\", "\\\\"), home.replace("\\", "/")}:
        text = text.replace(word, "~")
    try:
        name = getpass.getuser()
    except Exception:
        name = ""
    return text.replace(name, "user") if len(name) > 2 else text
