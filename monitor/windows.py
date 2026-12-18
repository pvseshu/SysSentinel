"""The programs of this computer, Windows or Mac: one fast sweep, grouped by app, with flags."""
from __future__ import annotations

import os
import re
import subprocess
import time
from collections import defaultdict, deque
from functools import lru_cache

import psutil

from . import native
from .busy import BusyTracker
from .host import MAC
from .model import Item

NCPU = psutil.cpu_count() or 1
GB = 1 << 30
MB = 1 << 20

# Programs people start by hand and forget. Only these can be called leftovers.
_RUNTIMES = re.compile(r"(pythonw?[\d.]*|node|javaw?|ruby|php|deno|bun)(\.exe)?", re.I)
_SHELLS = re.compile(r"-?(cmd|powershell|pwsh|bash|zsh|sh|fish)(\.exe)?", re.I)
# Docker Desktop and WSL forward the same port on purpose.
_RELAYS = {"wslrelay.exe", "com.docker.backend.exe", "wslhost.exe", "vpnkit.exe"}
# WSL is judged by what runs inside it, and Windows itself cannot be stopped.
_NEVER_BUSY = {"vmmem", "vmmemwsl", "system", "memory compression", "registry", "kernel_task"}
LEFTOVER_AGE = 2 * 86400
STDIN_PYTHON_AGE = 3600
IDLE_CPU_SHARE = 0.002      # under 0.2% of one core, averaged over its whole life


class Snapshot:
    __slots__ = ("ts", "cpu", "cores", "mem_total", "mem_used", "mem_free", "disk_r", "disk_w", "disk_busy", "net_rx", "net_tx",
                 "groups", "apps_mem", "vmmem", "vms_mem", "compressed", "procs", "threads", "took_ms", "mem_level", "asked")

    def __init__(self):
        self.mem_level, self.asked = None, 0


class GrowthTracker:
    """Flags memory that keeps climbing: a sample every 30 s, judged over the last 10 minutes."""

    STEP, KEEP, MIN_POINTS = 30.0, 20, 10

    def __init__(self):
        self.series, self.last = {}, 0.0

    def feed(self, now, mem_by_key):
        if now - self.last < self.STEP:
            return
        self.last = now
        for key in [k for k in self.series if k not in mem_by_key]:
            del self.series[key]
        for key, mem in mem_by_key.items():
            if mem > 60 * MB:
                self.series.setdefault(key, deque(maxlen=self.KEEP)).append(mem)

    def grown(self, key):
        """Bytes gained in the window if the rise is large and steady, else 0."""
        s = self.series.get(key)
        if not s or len(s) < self.MIN_POINTS:
            return 0
        gain = s[-1] - s[0]
        if gain < 150 * MB or gain < 0.25 * s[0]:
            return 0
        pts = list(s)
        rising = sum(b >= a * 0.995 for a, b in zip(pts, pts[1:]))
        return gain if rising >= 0.8 * (len(pts) - 1) else 0

    def minutes(self, key):
        return max(1, round((len(self.series.get(key, ())) - 1) * self.STEP / 60))


_PROJECT = re.compile(r"[\\/]([^\\/]+)[\\/](?:node_modules|venv|\.venv|env)[\\/]", re.I)
_SCRIPT = re.compile(r"\.(py|js|mjs|cjs|ts|jar)$", re.I)


def arguments(item):
    """The command line without the program itself."""
    cmd = item.cmd.strip()
    if item.path and cmd.lower().startswith(item.path.lower()):
        return cmd[len(item.path):].strip(' "')
    head, _, tail = cmd.partition(" ")
    return tail.strip() if head.strip('"').lower().endswith((item.name.lower(), item.name.lower().removesuffix(".exe"))) else cmd


def what_runs(item):
    """'vite.js in cryptobot_web' instead of 'node.exe': the script behind an interpreter, or an empty string."""
    if not _RUNTIMES.fullmatch(item.name):
        return ""
    if arguments(item).strip() == "-":
        return "script typed into a terminal"
    words, label, home = arguments(item).replace('"', "").split(), "", ""
    for n, w in enumerate(words):
        if w == "-m" and n + 1 < len(words):
            label = words[n + 1]
            break
        if not w.startswith("-") and _SCRIPT.search(w):
            parts = re.split(r"[\\/]+", w)
            label = parts[-1]
            home = parts[-2] if len(parts) > 2 else ""
            if label == "manage.py" and n + 1 < len(words):
                label += " " + words[n + 1]
            break
    if not label:
        return ""
    project = _PROJECT.search(item.cmd)
    where = project[1] if project else home
    return f"{label} in {where}" if where and where.lower() not in ("bin", "scripts", "nodejs") else label


def is_ancestor(pid, other, parents, depth=12):
    """True if pid started other, directly or through other processes."""
    while depth and other:
        other = parents.get(other, 0)
        if other == pid:
            return True
        depth -= 1
    return False


def port_conflicts(listeners, parents):
    """{pid: (port, [other pids])} for programs listening on the same address and port.

    listeners: [(family, ip, port, pid)]. A wildcard address overlaps every address of its family.
    """
    by_port = defaultdict(set)
    for family, ip, port, pid in listeners:
        by_port[(family, port)].add((ip, pid))
    out = {}
    for (_, port), entries in by_port.items():
        for ip, pid in entries:
            for ip2, pid2 in entries:
                if pid2 == pid or not (ip == ip2 or ip in ("0.0.0.0", "::") or ip2 in ("0.0.0.0", "::")):
                    continue
                if is_ancestor(pid, pid2, parents) or is_ancestor(pid2, pid, parents):
                    continue
                others = out.setdefault(pid, (port, []))[1]
                if pid2 not in others:
                    others.append(pid2)
    return out


def leftover_reason(name, cmd, age, cpu_seconds):
    """Why this looks like a forgotten process, or an empty string."""
    if not (_RUNTIMES.fullmatch(name) or _SHELLS.fullmatch(name)) or age <= 0 or cpu_seconds / age > IDLE_CPU_SHARE:
        return ""
    args = cmd.split()
    if name.lower().startswith("python") and len(args) == 2 and args[1] == "-" and age > STDIN_PYTHON_AGE:
        return f"'python -' has been waiting for input for {int(age // 3600)} h. It is probably stuck."
    if age > LEFTOVER_AGE:
        return f"Started {int(age // 86400)} days ago and has been almost idle since."
    return ""


def pick_leftovers(candidates, parents, names):
    """Keep one process per forgotten program. candidates: {pid: (name, cmd)} that look idle and old.

    A dev server is a chain (npm > node > node). Only the last one, which does the work, is worth showing.
    Shells and editor helpers count only when the program that opened them is gone.
    """
    busy_parents = {parents.get(pid) for pid in candidates}
    out = set()
    for pid, (name, cmd) in candidates.items():
        helper = _SHELLS.fullmatch(name) or "/.vscode/extensions/" in cmd.lower().replace("\\", "/")
        if helper and parents.get(pid) in names and parents.get(pid) != 1:      # 1 adopts what a closed program leaves on a Mac
            continue
        if pid not in busy_parents:
            out.add(pid)
    return out


def hidden_machines(names):
    """Process names that stand for a whole virtual machine: (the one that holds WSL or Docker, all others)."""
    if MAC:
        return {n for n in names if n in native.VMS or n.startswith("qemu-system")}, set()
    every = {n for n in names if n.startswith("vmmem")}
    # New versions of WSL carry their own name. Then a plain vmmem belongs to Hyper-V, the Windows Sandbox or an emulator.
    mine = {"vmmemwsl"} if "vmmemwsl" in every else {"vmmem"} & every
    return mine, every - mine


def share_out(snap, apps, system, compressed):
    """The size of a program on a Mac includes what macOS has compressed or moved to the disk, so all of them together can be
    larger than the memory. These are the parts that really are in memory. snap.asked keeps the sum of the programs."""
    snap.mem_used = min(snap.mem_total, apps + system + compressed)
    snap.mem_free = snap.mem_total - snap.mem_used
    snap.compressed = compressed
    snap.vmmem = min(snap.vmmem, apps)
    snap.apps_mem = apps - snap.vmmem


class Sampler:
    def __init__(self):
        self._prev = {}             # pid -> (created, cpu_seconds, rd, wr)
        self._static = {}           # (pid, created) -> (user, cmd, path)
        self._desc = {}             # path -> description
        self._conflicts, self._conflicts_at = {}, 0.0
        self._disk = self._net = None
        self._idle = {}             # disk number -> (idle time, clock), both in the disk driver's units
        self.growth, self.busy = GrowthTracker(), BusyTracker()
        # A first reading to compare with, so the very first numbers shown are already real.
        psutil.cpu_percent(percpu=True)
        self._t = time.perf_counter()
        self._prev = {r[0]: (r[3], r[4], r[6], r[7]) for r in native.processes()}
        self._rates(1.0, Snapshot())
        time.sleep(0.5)

    # -- static details, read once per process --
    def _details(self, pid, created):
        key = (pid, created)
        hit = self._static.get(key)
        if hit is None:
            user = cmd = path = ""
            try:
                p = psutil.Process(pid)
                try:
                    path = p.exe() or ""
                except (psutil.Error, OSError):
                    pass
                try:
                    cmd = " ".join(p.cmdline())
                except (psutil.Error, OSError):
                    pass
                try:
                    user = p.username().split("\\")[-1]
                except (psutil.Error, OSError):
                    pass
            except (psutil.Error, OSError):
                pass
            hit = self._static[key] = (user, cmd, path or native.path_of(pid))
        return hit

    def _description(self, path):
        if not path:
            return ""
        if path not in self._desc:
            try:
                self._desc[path] = native.file_description(path)
            except OSError:
                self._desc[path] = ""
        return self._desc[path]

    def _rates(self, dt, snap):
        disk = psutil.disk_io_counters()
        disk = (disk.read_bytes, disk.write_bytes) if disk else (0, 0)
        rx = tx = 0
        for nic, c in psutil.net_io_counters(pernic=True).items():
            if not nic.lower().startswith(native.VIRTUAL_NICS):
                rx, tx = rx + c.bytes_recv, tx + c.bytes_sent
        net = (rx, tx)
        pd, pn = self._disk or disk, self._net or net
        self._disk, self._net = disk, net
        snap.disk_r, snap.disk_w = (max(0, a - b) / dt for a, b in zip(disk, pd))
        snap.disk_busy = self._busiest_disk()
        snap.net_rx, snap.net_tx = (max(0, a - b) / dt for a, b in zip(net, pn))

    def _busiest_disk(self):
        """Percent of the time the busiest disk was working, as 'active time' in Task Manager. None if unknown."""
        now, shares = native.disk_idle(), []
        for n, (idle, clock) in now.items():
            old = self._idle.get(n)
            if old and clock > old[1]:
                shares.append(100 * (1 - (idle - old[0]) / (clock - old[1])))
        self._idle = now
        return min(100.0, max(0.0, max(shares))) if shares else None

    def _ports(self, now, parents, names):
        if now - self._conflicts_at > native.PORTS_EVERY:
            self._conflicts_at = now
            try:
                listeners = [x for x in native.listeners() if names.get(x[3], "").lower() not in _RELAYS]
                self._conflicts = port_conflicts(listeners, parents)
            except (psutil.Error, OSError, subprocess.SubprocessError):
                self._conflicts = {}
        return self._conflicts

    def sample(self) -> Snapshot:
        t0 = time.perf_counter()
        now = time.time()
        dt = max(0.05, t0 - self._t)
        self._t = t0
        raw = native.processes()

        snap = Snapshot()
        snap.ts = now
        snap.cores = psutil.cpu_percent(percpu=True)
        snap.cpu = sum(snap.cores) / max(1, len(snap.cores))
        vm = psutil.virtual_memory()
        snap.mem_total, snap.mem_free = vm.total, vm.available
        snap.mem_used = vm.total - vm.available
        snap.mem_level = native.pressure() if MAC else None     # None: judge by the percentage
        real = native.memory() if MAC else None
        self._rates(dt, snap)

        parents = {r[0]: r[1] for r in raw}
        names = {r[0]: r[2] for r in raw}
        born = {r[0]: r[3] for r in raw}
        conflicts = self._ports(now, parents, names)
        self.growth.feed(now, {(r[0], r[3]): r[5] for r in raw})

        prev, cur, alive, idle = self._prev, {}, set(), {}
        mine, loads = own_pids(), {}
        for r in raw:
            old = prev.get(r[0])
            if old and old[0] == r[3] and r[0] not in mine and r[2].lower() not in _NEVER_BUSY:
                cores = (r[4] - old[1]) / dt
                # If its whole life averages out to what it uses now, it has been busy since it started.
                always = r[3] and r[4] >= BusyTracker.CORE * cores * (now - r[3])
                loads[(r[0], r[3])] = (cores, r[3] if always else 0)
        self.busy.feed(now, loads)
        groups = defaultdict(list)
        snap.apps_mem = snap.vmmem = snap.vms_mem = snap.compressed = snap.threads = 0
        wsl_vm, other_vms = hidden_machines({r[2].lower() for r in raw})
        for pid, ppid, name, created, cpu_s, mem, rd, wr, threads, prio, _session in raw:
            cur[pid] = (created, cpu_s, rd, wr)
            alive.add((pid, created))
            cpu = r_rate = w_rate = 0.0
            old = prev.get(pid)
            if old and old[0] == created:
                cpu = max(0.0, (cpu_s - old[1]) / dt / NCPU * 100)
                r_rate, w_rate = max(0, rd - old[2]) / dt, max(0, wr - old[3]) / dt
            user, cmd, path = self._details(pid, created)
            it = Item(f"w{pid}:{created:.0f}", "win", name, pid=pid, ppid=ppid, cpu=min(cpu, 100.0), mem=mem,
                      rd=r_rate, wr=w_rate, started=created, user=user, cmd=cmd, path=path, threads=threads,
                      priority=prio)
            if pid in conflicts:
                port, others = conflicts[pid]
                who = ", ".join(f"{names.get(p, '?')} (PID {p})" for p in others[:3])
                it.flags.append(("duplicate", f"Port {port} is also in use by {who}."))
            why = self.busy.reason((pid, created), now, cpu * NCPU / 100, NCPU)
            if why:
                it.flags.append(("busy", why))
            it.extra["parent"] = names.get(ppid, "") if born.get(ppid, now) <= created else ""
            why = leftover_reason(name, cmd, now - created, cpu_s)
            if why:
                idle[pid] = (it, why)
            gain = self.growth.grown((pid, created))
            if gain:
                it.flags.append(("growing", f"Memory grew by {gain / MB:,.0f} MB in the last "
                                            f"{self.growth.minutes((pid, created))} minutes."))
            low = name.lower()
            if low in wsl_vm:
                snap.vmmem += mem
            elif low in other_vms:
                snap.vms_mem += mem
            elif low == "memory compression":
                snap.compressed += mem
            else:
                snap.apps_mem += mem
            snap.threads += threads
            groups[native.group(name, path).lower()].append(it)
        self._prev = cur
        for pid in pick_leftovers({p: (i.name, i.cmd) for p, (i, _) in idle.items()}, parents, names):
            idle[pid][0].flags.append(("leftover", idle[pid][1]))
        for key in [k for k in self._static if k not in alive]:
            del self._static[key]

        snap.asked = snap.apps_mem
        if real:
            share_out(snap, *real)
        snap.procs = len(raw)
        snap.groups = [self._group(low, procs) for low, procs in groups.items()]
        snap.took_ms = (time.perf_counter() - t0) * 1000
        return snap

    def _group(self, low, procs):
        procs.sort(key=lambda p: -p.mem)
        first = procs[0]
        path = next((p.path for p in procs if p.path), "")
        desc = self._description(path)
        users = {p.user for p in procs if p.user}
        g = Item(f"g:{low}", "win", desc or first.name, sub=first.name if desc else "", pid=first.pid, path=path,
                 cpu=sum(p.cpu for p in procs), mem=sum(p.mem for p in procs), rd=sum(p.rd for p in procs),
                 wr=sum(p.wr for p in procs), started=min((p.started for p in procs if p.started), default=0.0),
                 user=users.pop() if len(users) == 1 else ("several" if users else ""),
                 threads=sum(p.threads for p in procs), priority=max(p.priority for p in procs), cmd=first.cmd,
                 flags=[f for p in procs for f in p.flags])
        g.extra["exe"] = first.name
        g.extra["label"] = what_runs(first) if len(procs) == 1 else ""
        g.extra["procs"] = procs
        if len(procs) > 1:
            g.children = procs
            for p in procs:
                p.sub = f"PID {p.pid}"
                p.extra["label"] = what_runs(p)
        return g


@lru_cache(maxsize=1)                # walking up the process tree takes 100 ms, and the answer never changes
def own_pids():
    """This app and the launcher processes that started it (venv launcher, PyInstaller bootloader)."""
    pids, me = {os.getpid()}, psutil.Process()
    try:
        mine = me.name().lower()
        for parent in me.parents():
            if parent.name().lower() != mine:
                break
            pids.add(parent.pid)
    except psutil.Error:
        pass
    return frozenset(pids)
