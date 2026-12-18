"""Finds programs that keep a processor core busy without a break.

One full core is only about 3% of a 32-thread machine, so a stuck program looks harmless in a CPU column while it
keeps the fan running.
"""
from __future__ import annotations


class BusyTracker:
    CORE = 0.8              # share of one core that counts as busy
    MINUTES = 10
    SLACK = 3               # this many quieter readings in a row end the run

    def __init__(self):
        self.runs = {}      # key -> [busy since, quiet readings in a row]

    def feed(self, now, loads):
        """loads: {key: (cores in use, since)}. since is an earlier start if that is known to be busy time, else 0."""
        for key in [k for k in self.runs if k not in loads]:
            del self.runs[key]
        for key, (cores, since) in loads.items():
            run = self.runs.get(key)
            if cores >= self.CORE:
                if run:
                    run[1] = 0
                else:
                    self.runs[key] = [since or now, 0]
            elif run:
                run[1] += 1
                if run[1] >= self.SLACK:
                    del self.runs[key]

    def reason(self, key, now, cores, ncpu):
        """The explanation once the run is long enough, else an empty string."""
        run = self.runs.get(key)
        if not run or now - run[0] < self.MINUTES * 60:
            return ""
        what = "a full processor core" if cores < 1.5 else f"{cores:.0f} processor cores"
        return f"Running without a break for {span(now - run[0])}, using {what} ({max(cores, self.CORE) / ncpu * 100:.1f}% of this computer)."


def span(seconds):
    m = int(seconds // 60)
    if m < 60:
        return f"{m} min"
    return f"{m // 60} h {m % 60} min" if m < 2880 else f"{m // 1440} days"
