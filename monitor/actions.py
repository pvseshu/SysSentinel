"""Stop, restart and slow down, with the safety rules.

The rules live here and not in the UI: perform() checks again for itself, so no button, shortcut or window bug
can get past the protected list.
"""
from __future__ import annotations

import re
import time
from datetime import datetime

import psutil

from . import native
from .config import folder
from .shell import CommandError, run
from .windows import own_pids
from .wsl import DISTRO

PROTECTED = {
    "system", "registry", "smss", "csrss", "wininit", "winlogon", "services", "lsass", "svchost", "msmpeng", "dwm",
    "memory compression", "secure system", "lsaiso", "fontdrvhost", "system idle process",
}
LINUX_PROTECTED = re.compile(r"^(init|systemd.*|\(sd-pam\)|dbus-daemon|docker-desktop.*|relay.*|sessionleader|"
                             r"plan9|login|agetty|polkitd)$", re.I)

# (pattern, what breaks when it stops)
DATA_SERVICES = [
    (re.compile(r"clickhouse", re.I),
     "Stopping it ends every data load writing to it and every query reading from it."),
    (re.compile(r"^nifi(?!-process-control)", re.I),
     "Stopping it ends every running data flow. Queued data waits until NiFi starts again."),
    (re.compile(r"postgres|qdrant|mysql|mariadb|mongo|redis|elastic", re.I),
     "Stopping it disconnects every program that uses this database."),
]
HOST_SERVICES = re.compile(r"^(com\.docker\.|docker desktop|wslservice|wslhost|wslrelay|wsl\b)", re.I)

NORMAL, BELOW_NORMAL, IDLE = (psutil.NORMAL_PRIORITY_CLASS, psutil.BELOW_NORMAL_PRIORITY_CLASS,
                              psutil.IDLE_PRIORITY_CLASS)
PRIORITY = {"normal": (NORMAL, "normal"), "slow": (BELOW_NORMAL, "below normal"), "slowest": (IDLE, "lowest")}
ALLOWED = {"win": {"stop", "slow", "slowest", "normal"}, "wsl": {"stop", "slow"},
           "docker": {"stop", "start", "restart"}}


def _exe(item):
    return item.extra.get("exe") or item.name


def _stem(name):
    low = name.lower()
    return low[:-4] if low.endswith(".exe") else low


def _core(name):
    stem = _stem(name)
    return stem in PROTECTED or stem.startswith("vmmem")


def members(item):
    """The process rows behind a Windows group. A group of one keeps its process in extra."""
    return item.children or item.extra.get("procs") or [item]


def data_service(item):
    """What breaks if this stops, or an empty string if it is not a data service."""
    return next((effect for pattern, effect in DATA_SERVICES if pattern.search(item.name)), "")


def protected_reason(item):
    """Why this row can never be stopped, or an empty string."""
    if item.kind == "win":
        if _stem(_exe(item)).startswith("vmmem"):
            return "This is the WSL virtual machine. Use the Ubuntu and Docker tabs to act on what runs inside it."
        if _core(_exe(item)):
            return "Windows needs this process to run, so it can't be stopped here."
        own = own_pids()
        if all(p.pid in own for p in members(item)):
            return "This is SysSentinel itself."
    elif item.kind == "wsl" and (item.pid <= 2 or LINUX_PROTECTED.match(item.extra.get("comm") or item.name)):
        return "Ubuntu needs this process to run, so it can't be stopped here."
    return ""


def denied_reason(item):
    """Why the current user may not control this row, or an empty string."""
    if item.kind == "win" and not any(native.can_control(p.pid) for p in members(item)):
        if native.is_admin():
            return "Windows does not allow this, even for an administrator."
        return "Needs administrator rights. Use “Run as administrator” in the side bar."
    if item.kind == "wsl":
        me = item.extra.get("default_user", "")
        if me and me != "root" and item.user != me:
            return f"This process belongs to {item.user}. This app acts as {me} inside Ubuntu."
    return ""


def needs_double_confirm(item):
    return item.kind == "win" and _stem(_exe(item)) == "explorer"


def consequences(item, action):
    """Plain sentences for the confirm dialog."""
    if item.kind == "docker":
        return [{"stop": "The container stops. Its data is kept, and you can start it again here.",
                 "restart": "The container stops and starts again. Everything connected to it is cut off for a moment.",
                 "start": "The container starts with the settings it was created with."}[action]]
    if action == "stop" and item.kind == "wsl":
        return ["The process is asked to finish. If it is still running after 5 seconds, it is ended by force."]
    if action == "stop":
        n = len(members(item))
        lines = ["It closes right away. Unsaved work is lost." if n == 1
                 else f"All {n} processes close right away. Unsaved work is lost."]
        if HOST_SERVICES.match(_exe(item)):
            lines.append("Docker or WSL depends on this. Your containers and Ubuntu may stop too.")
        if needs_double_confirm(item):
            lines.append("The taskbar, the desktop and open folders disappear until Explorer starts again.")
        return lines
    if action == "normal":
        return ["It gets its normal share of the processor again."]
    return ["It keeps running, but gives way when other programs need the processor.",
            "Linux does not let you raise it again without root. Restarting the process resets it."
            if item.kind == "wsl" else "You can set it back to normal here at any time."]


def describe(item):
    if item.kind == "docker":
        return f"Docker: {item.name}"
    if item.kind == "wsl":
        return f"{DISTRO}: {item.name} (PID {item.pid})"
    procs = members(item)
    pids = f"PID {procs[0].pid}" if len(procs) == 1 else f"{len(procs)} processes"
    label = item.extra.get("label")
    return f"Windows: {_exe(item)}{', ' + label if label else ''} ({pids})"


def log(action, target, result):
    now = datetime.now()
    line = f"{now:%Y-%m-%d %H:%M:%S}\t{action}\t{target}\t{result}".replace("\n", " ").replace("\r", " ")
    try:
        with open(folder("logs") / f"actions_{now:%Y%m%d}.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


# ------------------------------------------------------------------ Windows

def _verified(items):
    """psutil handles for rows that are allowed and still the same process (Windows reuses PIDs)."""
    own, ok, skipped = own_pids(), [], 0
    for it in items:
        if it.pid in own or _core(_exe(it)):
            skipped += 1
            continue
        try:
            p = psutil.Process(it.pid)
            if abs(p.create_time() - it.started) < 2:
                ok.append(p)
        except psutil.NoSuchProcess:
            pass                    # already gone
        except psutil.AccessDenied:
            skipped += 1
    return ok, skipped


def stop_windows(item, grace=5.0):
    procs, skipped = _verified(members(item))
    if not procs and not skipped:
        return True, "It had already stopped."
    denied = []
    for p in procs:
        try:
            p.terminate()
        except psutil.NoSuchProcess:
            pass
        except psutil.Error:
            denied.append(p)
    _, alive = psutil.wait_procs([p for p in procs if p not in denied], timeout=grace)
    for p in alive:
        try:
            p.kill()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(alive, timeout=2)
    left, total = len(alive) + len(denied) + skipped, len(procs) + skipped
    if left:
        return False, f"{left} of {total} could not be stopped. They are protected, or need administrator rights."
    return True, "Stopped." if total == 1 else f"Stopped {total} processes."


def set_priority(item, action):
    level, label = PRIORITY[action]
    procs, skipped = _verified(members(item))
    failed, total = skipped, len(procs) + skipped
    if not total:
        return False, "It has already stopped."
    for p in procs:
        try:
            p.nice(level)
        except psutil.NoSuchProcess:
            pass
        except psutil.Error:
            failed += 1
    if failed:
        return False, f"{failed} of {total} did not allow a priority change."
    return True, f"Priority is now {label}."


# ------------------------------------------------------------------ Ubuntu

# True only while the PID still belongs to the process the user saw (same start time).
_GUARD = ('same() { s=$(sed "s/.*) //" /proc/$1/stat 2>/dev/null) && [ -n "$s" ] || return 1; '
          'set -- $s; [ "${20}" = "$START" ] && [ "$1" != Z ]; }\n')


def _wsl_sh(script):
    return run(["wsl.exe", "-d", DISTRO, "--exec", "sh", "-s"], stdin=script, timeout=15).strip()


def stop_wsl(item):
    pid, start = int(item.pid), int(item.extra["start"])
    out = _wsl_sh(f"START={start}\n{_GUARD}" + f"""
same {pid} || {{ echo GONE; exit 0; }}
kill {pid} 2>/dev/null || {{ echo DENIED; exit 0; }}
i=0; while [ $i -lt 25 ]; do same {pid} || {{ echo STOPPED; exit 0; }}; sleep 0.2; i=$((i+1)); done
kill -9 {pid} 2>/dev/null; sleep 0.5
same {pid} && echo ALIVE || echo FORCED
""")
    return {"GONE": (True, "It had already stopped."), "STOPPED": (True, "Stopped."),
            "FORCED": (True, "It did not answer, so it was ended by force."),
            "DENIED": (False, "Ubuntu did not allow it.")}.get(out, (False, "It is still running."))


def slow_wsl(item):
    pid, start = int(item.pid), int(item.extra["start"])
    out = _wsl_sh(f"START={start}\n{_GUARD}same {pid} || {{ echo GONE; exit 0; }}\n"
                  f"renice -n 10 -p {pid} >/dev/null 2>&1 && echo OK || echo DENIED\n")
    return {"OK": (True, "It now runs at low priority."),
            "GONE": (False, "It has already stopped.")}.get(out, (False, "Ubuntu did not allow it."))


# ------------------------------------------------------------------ entry points

def perform(item, action):
    """Run one action, log it, return (ok, message). Never raises. Blocks, so call it off the UI thread."""
    began = time.perf_counter()
    try:
        blocked = protected_reason(item)
        if action not in ALLOWED.get(item.kind, ()):
            ok, msg = False, f"{action} is not possible here."
        elif blocked:
            ok, msg = False, blocked
        elif item.kind == "docker":
            run(["docker", action, item.name], timeout=90)
            ok, msg = True, {"stop": "Stopped.", "start": "Started.", "restart": "Restarted."}[action]
        elif item.kind == "wsl":
            ok, msg = stop_wsl(item) if action == "stop" else slow_wsl(item)
        else:
            ok, msg = stop_windows(item) if action == "stop" else set_priority(item, action)
    except CommandError as e:
        ok, msg = False, str(e)
    except Exception as e:                                  # an action must never take the app down
        ok, msg = False, f"{type(e).__name__}: {e}"
    log(action, describe(item), f"{'ok' if ok else 'FAILED'}: {msg} ({time.perf_counter() - began:.1f}s)")
    return ok, msg


def shutdown_wsl():
    try:
        run(["wsl.exe", "--shutdown"], timeout=60)
        ok, msg = True, "WSL is shut down."
    except CommandError as e:
        ok, msg = False, str(e)
    log("shutdown-wsl", "all WSL systems", f"{'ok' if ok else 'FAILED'}: {msg}")
    return ok, msg
