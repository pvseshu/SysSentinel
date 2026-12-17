"""The one row type shared by Windows, WSL and Docker tables."""
from __future__ import annotations


class Item:
    """A process, a group of processes, or a container.

    cpu is always a percentage of the WHOLE machine (like Task Manager), so numbers can be
    compared between the Windows, Ubuntu and Docker tabs. mem is bytes.
    """

    __slots__ = ("key", "kind", "name", "sub", "pid", "ppid", "cpu", "mem", "rd", "wr", "started",
                 "user", "cmd", "path", "threads", "priority", "flags", "children", "extra")

    def __init__(self, key, kind, name, **kw):
        self.key = key
        self.kind = kind            # "win" | "wsl" | "docker"
        self.name = name
        self.sub = ""
        self.pid = 0
        self.ppid = 0
        self.cpu = 0.0
        self.mem = 0
        self.rd = 0.0               # bytes/s (Docker: total bytes since start)
        self.wr = 0.0
        self.started = 0.0          # unix time, 0 = unknown
        self.user = ""
        self.cmd = ""
        self.path = ""
        self.threads = 0
        self.priority = 0
        self.flags = []             # list of (kind, explanation)
        self.children = []
        self.extra = {}
        for k, v in kw.items():
            setattr(self, k, v)

    @property
    def count(self):
        return len(self.children) or 1

    def members(self):
        return self.children or [self]
