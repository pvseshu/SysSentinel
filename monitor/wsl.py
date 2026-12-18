"""Processes inside the Linux systems of WSL: Ubuntu, Debian, Kali, whatever is installed.

Two traps this module avoids:
* `free` inside Linux describes the whole WSL virtual machine, which Docker shares. The memory of Linux itself is
  the sum of its processes.
* `ps` reports CPU as an average since the process started. Current CPU needs two readings of /proc.

A stopped system is never touched, because any `wsl -d <name>` command would start it again.
"""
from __future__ import annotations

import re
import time

from .busy import BusyTracker
from .host import MAC
from .model import Item
from .shell import CommandError, run
from .windows import NCPU

if not MAC:
    import winreg

_LXSS = r"Software\Microsoft\Windows\CurrentVersion\Lxss"
_NOT_LINUX = re.compile(r"docker-desktop|rancher-desktop|podman-", re.I)        # container engines, shown as Docker
_STATES = {"running", "stopped", "installing", "uninstalling", "converting"}

_SCRIPT = r"""
echo "#SELF $$ $(id -un) $(getconf CLK_TCK)"
echo "#MEM"; head -n 5 /proc/meminfo
echo "#STAT"; cat /proc/[0-9]*/stat 2>/dev/null
echo "#IO"; grep -H -E '^(read|write)_bytes' /proc/[0-9]*/io 2>/dev/null
echo "#PS"; ps -ww -eo pid=,user:32=,ni=,rss=,etimes=,args= 2>/dev/null
exit 0
"""


def names():
    """The Linux systems installed for this user. Read from the registry: without WSL, wsl.exe would offer to install it."""
    if MAC:
        return []
    out = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _LXSS) as key:
            for n in range(winreg.QueryInfoKey(key)[0]):
                with winreg.OpenKey(key, winreg.EnumKey(key, n)) as one:
                    try:
                        out.append(winreg.QueryValueEx(one, "DistributionName")[0])
                    except OSError:
                        continue                                # half installed
    except OSError:
        pass
    return out


def linux_names():
    return [n for n in names() if not _NOT_LINUX.match(n)]


def short(name):
    """'Ubuntu' for Ubuntu-24.04, for places with little room."""
    return re.split(r"[-_.]?\d", name, maxsplit=1)[0] or name


class WslSnapshot:
    def __init__(self):
        self.ts = time.time()
        self.installed = False
        self.linux = []             # names of the Linux systems, without the container engines
        self.read = []              # those that were running and read
        self.distros = []           # [(name, state, version, is_default)]
        self.running = False
        self.items = []
        self.mem_ubuntu = 0         # sum of Ubuntu's processes
        self.vm_total = self.vm_used = self.vm_cache = 0
        self.cpu = 0.0
        self.message = ""
        self.nifi = None


def parse_distros(text):
    out = []
    for line in text.replace("\x00", "").splitlines()[1:]:
        default = line.lstrip().startswith("*")
        parts = line.replace("*", " ", 1).split()
        if len(parts) >= 3:
            out.append((parts[0], " ".join(parts[1:-1]), parts[-1], default))        # in some languages the state is two words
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
        self._prev, self._t, self.busy = {}, {}, BusyTracker()

    def _states(self, snap):
        """[(name, state, version, is_default)], with the state in English."""
        rows = parse_distros(run(["wsl.exe", "-l", "-v"]))
        if any(state.lower() not in _STATES for _, state, _, _ in rows):        # Windows in another language
            try:
                on = set(run(["wsl.exe", "-l", "--running", "-q"]).replace("\x00", "").split())
            except CommandError:
                on = set()                                      # it fails when nothing runs
            rows = [(name, "Running" if name in on else "Stopped", version, default) for name, _, version, default in rows]
        return rows

    def sample(self) -> WslSnapshot:
        snap = WslSnapshot()
        snap.linux = linux_names()
        snap.installed = bool(snap.linux)
        if not snap.installed:
            snap.message = "No Linux system is installed in WSL."
            return snap
        try:
            snap.distros = self._states(snap)
        except CommandError as e:
            snap.message = f"WSL is not available: {e}"
            return snap
        running = [name for name, state, _, _ in snap.distros if state == "Running" and name in snap.linux]
        for name in [n for n in self._t if n not in running]:
            del self._t[name]
            self._prev = {k: v for k, v in self._prev.items() if k[0] != name}
        if not running:
            snap.message = f"{snap.linux[0]} is not running." if len(snap.linux) == 1 else "No Linux system is running."
            return snap
        snap.running = True
        for name in running:
            try:
                text = run(["wsl.exe", "-d", name, "--exec", "sh", "-s"], stdin=_SCRIPT)
            except CommandError as e:
                snap.message = f"{name}: {e}"
                continue
            t = time.perf_counter()
            dt = t - self._t[name] if name in self._t else None
            self._t[name] = t
            self.fill(snap, parse_sample(text), dt, name)
            snap.read.append(name)
        self.finish(snap)
        return snap

    def fill(self, snap, parsed, dt, distro="Ubuntu"):
        """Add the processes of one Linux system."""
        self_pid, user_here, hz, mem, stat, io, ps = parsed
        # Every system in WSL shares one virtual machine, so these are the same whoever answers.
        snap.vm_total = mem.get("MemTotal", 0)
        snap.vm_cache = mem.get("Cached", 0) + mem.get("Buffers", 0)
        snap.vm_used = max(0, snap.vm_total - mem.get("MemFree", 0) - snap.vm_cache)
        cur = {k: v for k, v in self._prev.items() if k[0] != distro}
        for pid, user, ni, rss, etimes, args in ps:
            comm, ppid, ticks, threads, start = stat.get(pid, ("?", 0, 0, 0, 0))
            if pid == self_pid or ppid == self_pid or not start:
                continue                                        # this app's own reading command
            rw = io.get(pid, {})
            now = (start, ticks, rw.get("read", 0), rw.get("write", 0))
            cur[distro, pid] = now
            old = self._prev.get((distro, pid))
            cpu = rd = wr = 0.0
            if dt and old and old[0] == start:
                cpu = max(0.0, (ticks - old[1]) / hz / dt / NCPU * 100)
                rd, wr = max(0, now[2] - old[2]) / dt, max(0, now[3] - old[3]) / dt
            name, role = friendly_name(comm, args)
            it = Item(f"u{distro}:{pid}:{start}", "wsl", name, sub="" if name.startswith(comm) else comm,
                      pid=pid, ppid=ppid, cpu=min(cpu, 100.0), mem=rss, rd=rd, wr=wr, started=snap.ts - etimes,
                      user=user, cmd=args, threads=threads, priority=ni)
            it.extra.update(role=role, comm=comm, start=start, io=pid in io, default_user=user_here, distro=distro)
            snap.items.append(it)
            snap.mem_ubuntu += rss
            snap.cpu += it.cpu
            if role == "nifi":
                heap = re.search(r"-Xmx(\d+[kmgKMG]?)", args)
                it.extra["heap"] = heap[1] if heap else ""
                snap.nifi = it
        self._prev = cur

    def finish(self, snap):
        self.busy.feed(snap.ts, {i.key: (i.cpu * NCPU / 100, 0) for i in snap.items})
        for it in snap.items:
            why = self.busy.reason(it.key, snap.ts, it.cpu * NCPU / 100, NCPU)
            if why:
                it.flags.append(("busy", why))
        snap.items.sort(key=lambda i: -i.mem)
