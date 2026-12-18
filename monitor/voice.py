"""What the voice says. Short sentences: what happens, how much, and what it means."""
from __future__ import annotations

import re

from .native import bad_moment              # noqa: F401  part of when to speak

GB = 1 << 30
_SOUNDS = (("nifi", "nye fye"), ("clickhouse", "click house"), ("vmmemwsl", "the Linux virtual machine"), ("wsl", "W S L"),
           ("postgresql", "postgres"), ("uvicorn", "you vee corn"))


def name(text):
    """A program name as a person would say it."""
    text = re.sub(r"\.(exe|py|js|ts|cmd|bat)\b", "", text, flags=re.I)
    for written, spoken in _SOUNDS:
        text = re.sub(written, spoken, text, flags=re.I)
    text = re.sub(r"[^\w.+ ]|_", " ", text)
    return " ".join(text.split())[:60] or "A program"


def size(b):
    if b >= GB:
        return f"{b / GB:.1f}".removesuffix(".0") + " gigabytes"
    return f"{b / (1 << 20):.0f} megabytes"


def _who(item, label=None):
    inside = {"wsl": item.extra.get("distro") or "Linux", "docker": "Docker"}.get(item.kind, "")
    place = "in " + name(inside) if inside else "the virtual machine" if item.kind == "vm" else ""
    return " ".join(filter(None, (name(label or item.name), place)))


def total(pct, items):
    said = f"Attention. Memory is almost full. {pct:.0f} percent is in use."
    top = max(items, key=lambda i: i.mem, default=None)
    if top:
        said += f" The largest user is {_who(top)}, with {size(top.mem)}."
    return said + " Closing it would free memory."


def memory(item, limit):
    return (f"Attention. {_who(item)} is using a lot of memory. It has {size(item.mem)}, and your limit is {limit:g}. "
            "If you don't need it now, closing it frees that memory.")


def processor(item, limit):
    return (f"Attention. {_who(item)} is using a lot of processor time. It uses {item.cpu:.0f} percent of the processor, and your limit is {limit:g}. "
            "This can make the fan louder.")


def stuck(member, group):
    return (f"Attention. {_who(group, member.extra.get('label'))} may be stuck. It has kept the processor busy for "
            "10 minutes without a break. You can stop it under Needs attention.")


def status(cpu, mem, disk, words, flagged):
    """Said when the robot's face is clicked."""
    said = f"{words}. The processor is at {cpu:.0f} percent. Memory is {mem:.0f} percent full."
    if disk is not None:                # a Mac does not tell
        said += f" The disk is {disk:.0f} percent busy."
    if flagged:
        said += f" {flagged} thing{'s need' if flagged > 1 else ' needs'} attention."
    return said


def again(said):
    """A reminder: only the first two sentences."""
    return ". ".join(said.replace("Attention. ", "", 1).split(". ")[:2]).join(("Reminder. ", "."))


def join(sayings, most=2):
    """Several alerts at once become one short announcement."""
    said = " ".join(s if not n else s.replace("Attention. ", "Also, ", 1).replace("Reminder. ", "Also, ", 1) for n, s in enumerate(sayings[:most]))
    more = len(sayings) - most
    return said + (f" And {more} more. Open Sys Sentinel for details." if more > 0 else "")

