"""Processes inside Ubuntu WSL.

Two traps this module avoids:
* `free` inside Ubuntu describes the whole WSL virtual machine, which Docker shares. Ubuntu's own memory is
  the sum of its processes.
* `ps` reports CPU as an average since the process started. Current CPU needs two readings of /proc.

A stopped distro is never touched, because any `wsl -d Ubuntu` command would start it again.
"""
from __future__ import annotations

import re
import time

from .busy import BusyTracker
from .model import Item
from .shell import CommandError, run
from .windows import NCPU

DISTRO = "Ubuntu"

_SCRIPT = r"""
echo "#SELF $$ $(id -un) $(getconf CLK_TCK)"
echo "#MEM"; head -n 5 /proc/meminfo
echo "#STAT"; cat /proc/[0-9]*/stat 2>/dev/null
echo "#IO"; grep -H -E '^(read|write)_bytes' /proc/[0-9]*/io 2>/dev/null
echo "#PS"; ps -ww -eo pid=,user:32=,ni=,rss=,etimes=,args= 2>/dev/null
exit 0
"""


class WslSnapshot:
    def __init__(self):
        self.ts = time.time()
        self.distros = []           # [(name, state, version, is_default)]
        self.running = False
        self.items = []
        self.mem_ubuntu = 0         # sum of Ubuntu's processes
        self.vm_total = self.vm_used = self.vm_cache = 0
        self.cpu = 0.0
        self.user = ""
        self.message = ""
        self.nifi = None


def parse_distros(text):
    out = []
    for line in text.replace("\x00", "").splitlines()[1:]:
        default = line.lstrip().startswith("*")
        parts = line.replace("*", " ", 1).split()
        if len(parts) >= 3:
            out.append((" ".join(parts[:-2]), parts[-2], parts[-1], default))
    return out


def friendly_name(comm, args):
    """(name, role). Four different Java processes are 'java' to ps; tell them apart."""
    # The class being started, not the -Dorg.apache.nifi.bootstrap... settings that every one of them carries.
    main = next((w for w in args.split() if w.startswith("org.apache.nifi.")), "")
    if main:
        base = "NiFi Registry" if ".registry." in main else "NiFi"
        if ".bootstrap." in main:
            return f"{base} bootstrap", "nifi-helper"
        return base, "nifi-registry" if ".registry." in main else "nifi"
    if comm in ("java", "python3", "python", "node", "sh", "bash"):
        for word in args.split()[1:]:
            if not word.startswith("-") and ":" not in word:
                tail = word.rstrip("/").rsplit("/", 1)[-1]
                if tail:
                    return f"{comm}: {tail}", ""
    return comm, ""


def parse_sample(text):
    section, parts = "", {"MEM": [], "STAT": [], "IO": [], "PS": []}
    me = ("0", "", "100")
    for line in text.splitlines():
        if line.startswith("#SELF"):
            me = tuple(line.split()[1:4])
        elif line in ("#MEM", "#STAT", "#IO", "#PS"):
            section = line[1:]
        elif section:
            parts[section].append(line)
    mem = {}
    for line in parts["MEM"]:
        k, _, v = line.partition(":")
        if v.split():
            mem[k] = int(v.split()[0]) * 1024
    stat = {}
    for line in parts["STAT"]:
        head, _, tail = line.rpartition(") ")
        pid, _, comm = head.partition(" (")
        f = tail.split()
        if pid.isdigit() and len(f) > 19:
            # f[0] is field 3 of proc(5): ppid=4, utime=14, stime=15, threads=20, starttime=22
            stat[int(pid)] = (comm, int(f[1]), int(f[11]) + int(f[12]), int(f[17]), int(f[19]))
    io = {}
    for line in parts["IO"]:
        m = re.match(r"/proc/(\d+)/io:(read|write)_bytes: (\d+)", line)
        if m:
            io.setdefault(int(m[1]), {})[m[2]] = int(m[3])
    ps = []
    for line in parts["PS"]:
        f = line.split(None, 5)
        if len(f) >= 5 and f[0].isdigit():
            ni = int(f[2]) if f[2].lstrip("-").isdigit() else 0
            ps.append((int(f[0]), f[1], ni, int(f[3]) * 1024, int(f[4]), f[5] if len(f) > 5 else ""))
    return int(me[0]), me[1], int(me[2]), mem, stat, io, ps


class WslSampler:
    def __init__(self):
        self._prev, self._t, self.busy = {}, None, BusyTracker()

    def sample(self) -> WslSnapshot:
        snap = WslSnapshot()
        try:
            snap.distros = parse_distros(run(["wsl.exe", "-l", "-v"]))
        except CommandError as e:
            snap.message = f"WSL is not available: {e}"
            return snap
        state = next((d[1] for d in snap.distros if d[0] == DISTRO), None)
        if state != "Running":
            self._prev, self._t = {}, None
            snap.message = f"{DISTRO} is not running." if state else f"No WSL system named {DISTRO} is installed."
            return snap
        try:
            text = run(["wsl.exe", "-d", DISTRO, "--exec", "sh", "-s"], stdin=_SCRIPT)
        except CommandError as e:
            snap.running, snap.message = True, str(e)
            return snap
        t = time.perf_counter()
        dt = t - self._t if self._t else None
        self._t = t
        self.fill(snap, parse_sample(text), dt)
        return snap

    def fill(self, snap, parsed, dt):
        self_pid, snap.user, hz, mem, stat, io, ps = parsed
        snap.running = True
        snap.vm_total = mem.get("MemTotal", 0)
        snap.vm_cache = mem.get("Cached", 0) + mem.get("Buffers", 0)
        snap.vm_used = max(0, snap.vm_total - mem.get("MemFree", 0) - snap.vm_cache)
        cur = {}
        for pid, user, ni, rss, etimes, args in ps:
            comm, ppid, ticks, threads, start = stat.get(pid, ("?", 0, 0, 0, 0))
            if pid == self_pid or ppid == self_pid or not start:
                continue                                        # this app's own reading command
            rw = io.get(pid, {})
            now = (start, ticks, rw.get("read", 0), rw.get("write", 0))
            cur[pid] = now
            old = self._prev.get(pid)
            cpu = rd = wr = 0.0
            if dt and old and old[0] == start:
                cpu = max(0.0, (ticks - old[1]) / hz / dt / NCPU * 100)
                rd, wr = max(0, now[2] - old[2]) / dt, max(0, now[3] - old[3]) / dt
            name, role = friendly_name(comm, args)
            it = Item(f"u{pid}:{start}", "wsl", name, sub="" if name.startswith(comm) else comm,
                      pid=pid, ppid=ppid, cpu=min(cpu, 100.0), mem=rss, rd=rd, wr=wr, started=snap.ts - etimes,
                      user=user, cmd=args, threads=threads, priority=ni)
            it.extra.update(role=role, comm=comm, start=start, io=pid in io, default_user=snap.user)
            snap.items.append(it)
            snap.mem_ubuntu += rss
            snap.cpu += it.cpu
            if role == "nifi":
                heap = re.search(r"-Xmx(\d+[kmgKMG]?)", args)
                it.extra["heap"] = heap[1] if heap else ""
                snap.nifi = it
        self._prev = cur
        self.busy.feed(snap.ts, {i.key: (i.cpu * NCPU / 100, 0) for i in snap.items})
        for it in snap.items:
            why = self.busy.reason(it.key, snap.ts, it.cpu * NCPU / 100, NCPU)
            if why:
                it.flags.append(("busy", why))
        snap.items.sort(key=lambda i: -i.mem)
