"""The version, and a report for problems that holds nothing private."""
from __future__ import annotations

import platform
import sys

VERSION = "1.0.1"
AUTHOR = "Venkata Sesharao Puvvada (Seshu)"
EMAIL = ""                              # shown on the About page if there is one
HOME = "https://github.com/pvseshu/SysSentinel"
ISSUES = HOME + "/issues"
PROMISE = ("Free, with no ads. No information about you or your programs is sent anywhere. The app goes online to measure the ping, to look up "
           "your public address, and once a day to add one to an anonymous count of users (only Windows or Mac and the version). "
           "Each can be turned off in Settings.")


def report(system=None, wsl=None, docker=None, vms=None, screen="", memory=0, errors=""):
    """Plain text to paste into a problem report: no names of programs, people, computers or networks."""
    def have(value):
        return "yes" if value else "no"

    def state(s, running):
        return "not read yet" if s is None else "not installed" if not s.installed else "running" if running else "not running"

    lines = [f"SysSentinel {VERSION} ({'program' if getattr(sys, 'frozen', False) else 'from source'})",
             f"System: {(system and system.os) or platform.system()} {platform.version()}, {platform.machine()}",
             f"Processor: {(system and system.cpu_name) or 'not read yet'}",
             f"Screen: {screen}", f"Memory used by the app: {memory / 1e6:.0f} MB"]
    if system:
        lines += [f"Graphics: {', '.join(g.name for g in system.gpus) or 'not found'}",
                  f"Temperatures: processor {have(system.cpu_temp is not None)}, graphics {have(system.gpu_temp is not None)}, "
                  f"drives {sum(d.temp is not None for d in system.drives)} of {len(system.drives)}"]
    else:
        lines.append("Graphics and temperatures: open the System screen once to include them")
    lines += [f"WSL: {state(wsl, wsl and wsl.running)}{f', Linux systems: {len(wsl.linux)}' if wsl and wsl.linux else ''}",
              f"Docker: {state(docker, docker and docker.running)}",
              f"Virtual machines: {state(vms, vms and any(i.extra['state'] == 'running' for i in vms.items))}{f', {len(vms.items)} known' if vms and vms.items else ''}",
              "", "Last errors:", errors or "none"]
    return "\n".join(lines)
