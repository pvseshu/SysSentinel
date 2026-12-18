"""One hour of samples in memory, optional 7 days in SQLite, and the alert rules."""
from __future__ import annotations

import sqlite3
import time
from collections import defaultdict, deque

from . import voice

ITEM_STEP = 10          # seconds between per-item samples
KEEP_TOP = 15           # items kept per sample, for memory and for CPU
GB = 1 << 30


class History:
    def __init__(self, hours=1.0):
        self.span = hours * 3600
        self.totals = deque()       # (ts, cpu %, mem %)
        self.items = deque()        # (ts, {key: (cpu, mem)})
        self.labels = {}            # key -> (name, kind)
        self._last_item = 0.0

    def add_total(self, ts, cpu, mem_pct):
        self.totals.append((ts, cpu, mem_pct))
        self._trim(self.totals, ts)

    def add_items(self, ts, items):
        """Returns the stored row, or None when it is not yet time for the next one."""
        if ts - self._last_item < ITEM_STEP - 0.5:
            return None
        self._last_item = ts
        keep = {i.key: i for i in sorted(items, key=lambda i: -i.mem)[:KEEP_TOP]}
        keep.update((i.key, i) for i in sorted(items, key=lambda i: -i.cpu)[:KEEP_TOP])
        row = {k: (i.cpu, i.mem) for k, i in keep.items()}
        self.labels.update((k, (i.name, i.kind)) for k, i in keep.items())
        self.items.append((ts, row))
        self._trim(self.items, ts)
        return row

    def _trim(self, dq, ts):
        while dq and dq[0][0] < ts - self.span:
            dq.popleft()

    def top(self, metric, n=5):
        return top_series(self.items, self.labels, metric, n)


def top_series(samples, labels, metric, n=5):
    """[(key, name, kind, [(ts, value or None)])] for the n items with the highest average."""
    col = 0 if metric == "cpu" else 1
    total = defaultdict(float)
    for _, row in samples:
        for key, v in row.items():
            total[key] += v[col]
    best = sorted(total, key=lambda k: -total[k])[:n]
    return [(k, *labels.get(k, (k, "win")), [(ts, row[k][col] if k in row else None) for ts, row in samples])
            for k in best]


class Archive:
    """Minute averages for 7 days. Only opened when the user turns it on."""

    DAYS = 7

    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS total(ts INTEGER PRIMARY KEY, cpu REAL, mem REAL);
            CREATE TABLE IF NOT EXISTS item(ts INTEGER, key TEXT, name TEXT, kind TEXT, cpu REAL, mem REAL);
            CREATE INDEX IF NOT EXISTS item_ts ON item(ts);""")
        self._minute, self._totals, self._rows = None, [], []

    def add(self, ts, cpu, mem, row, labels):
        minute = int(ts // 60) * 60
        if self._minute is not None and minute != self._minute:
            self.flush(labels)
        self._minute = minute
        self._totals.append((cpu, mem))
        if row:
            self._rows.append(row)

    def flush(self, labels):
        if not self._totals:
            return
        n = len(self._totals)
        self.db.execute("INSERT OR REPLACE INTO total VALUES(?,?,?)",
                        (self._minute, sum(t[0] for t in self._totals) / n, sum(t[1] for t in self._totals) / n))
        acc = defaultdict(list)
        for row in self._rows:
            for k, v in row.items():
                acc[k].append(v)
        self.db.executemany("INSERT INTO item VALUES(?,?,?,?,?,?)", [
            (self._minute, k, *labels.get(k, (k, "win")),
             sum(v[0] for v in vs) / len(vs), sum(v[1] for v in vs) / len(vs)) for k, vs in acc.items()])
        cutoff = int(time.time()) - self.DAYS * 86400
        self.db.execute("DELETE FROM total WHERE ts<?", (cutoff,))
        self.db.execute("DELETE FROM item WHERE ts<?", (cutoff,))
        self.db.commit()
        self._totals, self._rows = [], []

    def load(self, hours, metric, points=360):
        since = int(time.time() - hours * 3600)
        step = max(60, int(hours * 3600 / points))
        totals = self.db.execute("SELECT ts/?*?, avg(cpu), avg(mem) FROM total WHERE ts>=? GROUP BY 1 ORDER BY 1",
                                 (step, step, since)).fetchall()
        samples, labels = defaultdict(dict), {}
        for ts, key, name, kind, cpu, mem in self.db.execute(
                "SELECT ts/?*?, key, name, kind, avg(cpu), avg(mem) FROM item WHERE ts>=? GROUP BY 1, 2 ORDER BY 1",
                (step, step, since)):
            samples[ts][key] = (cpu, mem)
            labels[key] = (name, kind)
        return totals, top_series(sorted(samples.items()), labels, metric)

    def close(self, labels):
        self.flush(labels)
        self.db.close()


class Alerts:
    """Memory of the whole machine, or one item over its limit for longer than a minute."""

    COOLDOWN = 15 * 60

    def __init__(self, settings):
        self.s = settings
        self._since, self._sent = {}, {}
        self.current = set()            # (key, title) of everything over a limit right now

    def check(self, now, mem_pct, items, level=None):
        """[(key, title, text, what the voice says)] to announce now. Each one repeats at most every 15 minutes.

        level: what the system itself says about its memory. At 0 it is fine, however full it is."""
        s = self.s
        if not s["alerts"]:
            self._since.clear()
            self.current = set()
            return []
        over = {}
        if mem_pct > s["alert_total_mem"] and level != 0:
            over["total"] = ("Memory is almost full", f"{mem_pct:.0f}% of RAM is in use.", voice.total(mem_pct, items))
        for i in items:
            if i.mem > s["alert_item_mem_gb"] * GB:
                over[i.key + "|mem"] = (f"{i.name} is using a lot of memory",
                                        f"{i.mem / GB:.1f} GB, above your {s['alert_item_mem_gb']:g} GB limit.",
                                        voice.memory(i, s["alert_item_mem_gb"]))
            if i.cpu > s["alert_item_cpu"]:
                over[i.key + "|cpu"] = (f"{i.name} is using a lot of CPU",
                                        f"{i.cpu:.0f}% of the processor, above your {s['alert_item_cpu']:g}% limit.",
                                        voice.processor(i, s["alert_item_cpu"]))
        for i in items:
            for m in i.children or [i]:
                for why in (w for kind, w in m.flags if kind == "busy"):
                    over[m.key + "|busy"] = (f"{m.extra.get('label') or i.name} may be stuck", why + " Click for details.",
                                             voice.stuck(m, i))
        self._since = {k: self._since.get(k, now) for k in over}
        self.current = {(k.split("|")[0], v[0]) for k, v in over.items()}
        fired = []
        for k, (title, text, said) in over.items():
            stuck = k.endswith("|busy")             # already judged over 10 minutes, and announced only once
            wait, pause = 0 if stuck or k == "total" else s["alert_seconds"], 1e9 if stuck else self.COOLDOWN
            if now - self._since[k] >= wait and now - self._sent.get(k, -1e12) >= pause:
                self._sent[k] = now
                fired.append((k.split("|")[0], title, text, said))
        return fired
