"""Docker containers, read with the docker command line."""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

from .busy import BusyTracker
from .model import Item
from .shell import CommandError, run
from .windows import NCPU

_UNITS = {"b": 1, "kb": 1e3, "mb": 1e6, "gb": 1e9, "tb": 1e12,
          "kib": 1 << 10, "mib": 1 << 20, "gib": 1 << 30, "tib": 1 << 40}


class DockerSnapshot:
    def __init__(self):
        self.ts = time.time()
        self.installed = True
        self.running = False        # is the Docker engine answering
        self.items = []
        self.mem = 0
        self.cpu = 0.0
        self.message = ""


def parse_size(text):
    m = re.match(r"\s*([\d.]+)\s*([a-zA-Z]+)", text or "")
    return float(m[1]) * _UNITS.get(m[2].lower(), 1) if m else 0.0


def parse_pair(text):
    a, _, b = (text or "").partition("/")
    return parse_size(a), parse_size(b)


def parse_label(labels, key):
    m = re.search(rf"(?:^|,){re.escape(key)}=([^,]*)", labels or "")
    return m[1] if m else ""


def _json_lines(text):
    return [json.loads(line) for line in text.splitlines() if line.startswith("{")]


def build_items(ps_rows, stat_rows):
    stats = {s["Name"]: s for s in stat_rows}
    items = []
    for row in ps_rows:
        name = row.get("Names", "").split(",")[0]
        state = row.get("State", "")
        s = stats.get(name, {}) if state in ("running", "paused", "restarting") else {}
        mem, limit = parse_pair(s.get("MemUsage", ""))
        net_in, net_out = parse_pair(s.get("NetIO", ""))
        rd, wr = parse_pair(s.get("BlockIO", ""))
        try:
            cpu = float(s.get("CPUPerc", "0").rstrip("%")) / NCPU       # docker: 100% means one core
        except ValueError:
            cpu = 0.0
        status = row.get("Status", "")
        it = Item(f"d:{name}", "docker", name, sub=row.get("Image", "").split("@")[0], cpu=cpu, mem=int(mem),
                  rd=rd, wr=wr, cmd=row.get("Command", "").strip('"'))
        it.threads = int(s["PIDs"]) if s.get("PIDs", "").isdigit() else 0
        it.extra.update(id=row.get("ID", "")[:12], state=state, status=status, limit=limit, net_in=net_in,
                        net_out=net_out, ports=row.get("Ports", ""), created=row.get("RunningFor", ""),
                        uptime=re.sub(r"^Up ", "", status) if state == "running" else "",
                        project=parse_label(row.get("Labels", ""), "com.docker.compose.project"))
        if "(unhealthy)" in status:
            it.flags.append(("unhealthy", "Docker's health check is failing for this container."))
        if state == "restarting":
            it.flags.append(("unhealthy", "This container keeps crashing and restarting."))
        items.append(it)
    items.sort(key=lambda i: (i.extra["state"] != "running", -i.mem, i.name))
    return items


class DockerSampler:
    def __init__(self):
        self._pool = ThreadPoolExecutor(2, thread_name_prefix="docker")
        self._last_stats, self.busy = [], BusyTracker()

    def sample(self) -> DockerSnapshot:
        snap = DockerSnapshot()
        fmt = ["--format", "{{json .}}"]
        stats = self._pool.submit(run, ["docker", "stats", "--no-stream", *fmt])    # takes ~2 s by design
        try:
            rows = _json_lines(run(["docker", "ps", "-a", *fmt]))
        except (CommandError, ValueError) as e:
            stats.exception()
            self._last_stats = []
            text = str(e)
            snap.installed = "not installed" not in text
            snap.message = ("Docker is not installed." if "not installed" in text else
                            text if "did not answer" in text else "Docker Desktop is not running.")
            return snap
        snap.running = True
        try:
            self._last_stats = _json_lines(stats.result())
        except (CommandError, ValueError) as e:
            snap.message = f"Showing the previous numbers: {e}"
        snap.items = build_items(rows, self._last_stats)
        now = time.time()
        self.busy.feed(now, {i.key: (i.cpu * NCPU / 100, 0) for i in snap.items})
        for it in snap.items:
            why = self.busy.reason(it.key, now, it.cpu * NCPU / 100, NCPU)
            if why:
                it.flags.append(("busy", why))
        snap.mem = sum(i.mem for i in snap.items)
        snap.cpu = sum(i.cpu for i in snap.items)
        return snap

    def close(self):
        self._pool.shutdown(wait=False, cancel_futures=True)
