"""What the voice says. Short sentences: what happens, how much, and what it means."""
from __future__ import annotations

import ctypes
import re

GB = 1 << 30
WHERE = {"wsl": "in Ubuntu", "docker": "in Docker"}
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
    return " ".join(filter(None, (name(label or item.name), WHERE.get(item.kind))))


def total(pct, items):
    said = f"Attention. Memory is almost full. {pct:.0f} percent is in use."
    top = max(items, key=lambda i: i.mem, default=None)
    if top:
        said += f" The biggest user is {_who(top)}, with {size(top.mem)}."
    return said + " Closing it would help."


def memory(item, limit):
    return (f"Attention. {_who(item)} is using a lot of memory. It has {size(item.mem)}, and your limit is {limit:g}. "
            "If you don't need it now, closing it frees that memory.")


def processor(item, limit):
    return (f"Attention. {_who(item)} is working very hard. It uses {item.cpu:.0f} percent of the processor, and your limit is {limit:g}. "
            "That can make the fan loud.")


def stuck(member, group):
    return (f"Attention. {_who(group, member.extra.get('label'))} may be stuck. It has kept the processor busy for "
            "10 minutes without a break. You can stop it under Needs attention.")


def status(cpu, mem, disk, words, flagged):
    """Said when the robot's face is clicked."""
    said = f"{words}. The processor is at {cpu:.0f} percent. Memory is {mem:.0f} percent full. The disk is {disk:.0f} percent busy."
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
    return said + (f" And {more} more. Look at Sys Sentinel." if more > 0 else "")


def bad_moment():
    """True while a game, a full-screen video or a presentation is running, or the screen is locked."""
    state = ctypes.c_int(5)
    try:
        ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
    except (OSError, AttributeError):
        return False
    return state.value in (1, 2, 3, 4)
