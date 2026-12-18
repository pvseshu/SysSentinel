"""Adds one to an anonymous count of users, once a day. GoatCounter shows the owner how many computers used the program on a
day, as Windows or Mac and the version. Nothing else is sent: no names, no ID that stays the same. GoatCounter does not
store the address of the computer. It can be turned off in Settings, and a run from source never counts."""
from __future__ import annotations

import random
import sys
import threading
import time
import urllib.parse
import urllib.request

from .about import VERSION
from .host import MAC

CODE = "syssentinel"        # the GoatCounter site, https://syssentinel.goatcounter.com. Empty: nothing is ever sent
URL = "https://{code}.goatcounter.com/count"


def page():
    return f"/{'mac' if MAC else 'windows'}/{VERSION}"


def message():
    """All that is sent, as the counting image of a web page would: the page, its title, and a random number against caches."""
    return {"p": page(), "t": f"SysSentinel {VERSION}", "rnd": str(random.randrange(10**9))}


def agent():
    """Names the program. GoatCounter only counts what looks like a browser, so it starts the way a browser does."""
    system = "Macintosh; Mac OS X" if MAC else "Windows NT 10.0; Win64; x64"
    return f"Mozilla/5.0 ({system}) SysSentinel/{VERSION}"


def today():
    return time.strftime("%Y-%m-%d")


def due(settings, day=None):
    return bool(CODE and getattr(sys, "frozen", False) and settings["count_me"] and settings["asked_start"]
                and settings["counted_on"] != (day or today()))


def send(timeout=10):
    request = urllib.request.Request(URL.format(code=CODE) + "?" + urllib.parse.urlencode(message()), headers={"User-Agent": agent()})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            return 200 <= answer.status < 300
    except (OSError, ValueError):
        return False


def maybe(settings):
    """Called now and then by the window. Marks the day first, so a computer that is offline is simply not counted."""
    if due(settings):
        settings["counted_on"] = today()
        settings.save()
        threading.Thread(target=send, daemon=True).start()
