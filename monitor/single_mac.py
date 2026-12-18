"""One copy at a time on a Mac: a locked file says that the app runs, and a socket next to it carries the message."""
from __future__ import annotations

import fcntl
import os
import socket
import sys
import tempfile
import threading
import time

WAIT = "--wait"
_BASE = os.path.join(tempfile.gettempdir(), os.environ.get("SYSSENTINEL_NAME", "SysSentinel"))      # a folder of this user only
_held = []                              # open files and objects that live as long as the app


def _build():
    """The same for every start of one build."""
    if not getattr(sys, "frozen", False):
        return "source"
    info = os.stat(sys.executable)
    return f"{info.st_size}.{info.st_mtime_ns}"


def _take():
    f = open(_BASE + ".lock", "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return False
    _held.append(f)
    return True


def _tell(words):
    """Send words to the running copy and return its answer, or an empty string."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(2)
            s.connect(_BASE + ".sock")
            s.sendall(words.encode())
            s.shutdown(socket.SHUT_WR)
            return s.recv(64).decode()
    except OSError:
        return ""


def claim(args=()):
    """False if this start should end, because the running copy was shown instead."""
    if _take():
        return True
    if WAIT not in args and _tell("show " + _build()) == "ok":
        return False
    _tell("quit")
    end = time.time() + 8
    while time.time() < end and not _take():
        time.sleep(0.1)
    return True


def listen(show, leave):
    """Call show or leave, on the window's thread, when another start asks for it. Costs nothing while waiting."""
    from PySide6.QtCore import QObject, Signal

    class Call(QObject):
        asked = Signal(int)

    call = Call()
    call.asked.connect(lambda n: (show, leave)[n]())
    try:
        if os.path.exists(_BASE + ".sock"):
            os.unlink(_BASE + ".sock")
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(_BASE + ".sock")
        server.listen(2)
    except OSError:
        return                          # the app still works, a second start just can't talk to it

    def wait():
        while True:
            try:
                link, _ = server.accept()
                with link:
                    link.settimeout(2)
                    words = link.recv(200).decode("utf-8", "replace")
                    same = words == "show " + _build()
                    link.sendall(b"ok" if same else b"no")
            except OSError:
                continue
            if same or words == "quit":
                call.asked.emit(0 if same else 1)

    _held.extend((server, call))
    threading.Thread(target=wait, daemon=True).start()
