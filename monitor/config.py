"""Settings and folders."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

from .host import MAC

DEFAULTS = {
    "heavy_mem_gb": 1.0,            # the "Heavy only" filter
    "heavy_cpu": 20.0,
    "level_warn": 75.0,             # percent where gauges turn amber, and red
    "level_bad": 90.0,
    "alerts": True,
    "voice": True,                  # say alerts out loud
    "popup": False,                 # a Windows message in the corner of the screen as well
    "alert_total_mem": 85.0,        # percent of RAM
    "alert_item_mem_gb": 12.0,      # one app / process / container
    "alert_item_cpu": 40.0,         # percent of the machine
    "alert_seconds": 60,
    "keep_history": False,          # 7 days in SQLite
    "close_to_tray": False,
    "robot_style": False,           # armour plates instead of rounded glass
    "online": True,                 # ping and public address on the System screen
    "desktop_panel": False,
    "panel_on_top": False,
    "panel_small": False,           # only the main readings
    "panel_pos": "",                # "x,y" after it was moved
    "asked_start": False,           # the question about starting with the computer was shown
    "count_me": True,               # the anonymous count of users, see count.py
    "counted_on": "",               # the day it was last counted
}


_base = None


def _move_in(old, new):
    """Versions before 1.0 kept everything next to the program. Copy it once; the old files stay where they are."""
    if (new / "data").exists() or not (old / "data" / "settings.json").exists():
        return
    (new / "data").mkdir(parents=True)
    try:
        if (old / "data" / "history.sqlite").exists():
            source, target = sqlite3.connect(old / "data" / "history.sqlite"), sqlite3.connect(new / "data" / "history.sqlite")
            source.backup(target)
            source.close()
            target.close()
    except sqlite3.Error:
        pass
    if (old / "logs").exists():
        shutil.copytree(old / "logs", new / "logs", dirs_exist_ok=True)
    shutil.copy2(old / "data" / "settings.json", new / "data" / "settings.json")


def base_dir() -> Path:
    """The usual folder of this user for the program, the project folder when running from source.
    SYSSENTINEL_DATA names another one, which the checks use."""
    global _base
    if _base is None:
        if os.environ.get("SYSSENTINEL_DATA"):
            _base = Path(os.environ["SYSSENTINEL_DATA"])
        elif not getattr(sys, "frozen", False):
            _base = Path(__file__).resolve().parent.parent
        elif MAC:
            _base = Path.home() / "Library" / "Application Support" / "SysSentinel"
        else:
            _base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SysSentinel"
            try:
                _move_in(Path(sys.executable).parent, _base)
            except OSError:
                pass
        _base.mkdir(parents=True, exist_ok=True)
    return _base


def folder(name) -> Path:
    path = base_dir() / name
    path.mkdir(parents=True, exist_ok=True)
    return path


class Settings(dict):
    def __init__(self, path=None):
        super().__init__(DEFAULTS)
        self.path = Path(path) if path else folder("data") / "settings.json"
        try:
            saved = json.loads(self.path.read_text("utf-8"))
            self.update({k: type(DEFAULTS[k])(v) for k, v in saved.items() if k in DEFAULTS})
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(self), indent=2), "utf-8")
        tmp.replace(self.path)
