"""Settings and folders."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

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
    "panel_pos": "",                # "x,y" after it was moved
}


def base_dir() -> Path:
    """Next to the .exe when packaged, the project folder otherwise; a user folder if that is read-only."""
    here = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
    if os.access(here, os.W_OK) and "program files" not in str(here).lower():
        return here
    alt = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SysSentinel"
    alt.mkdir(parents=True, exist_ok=True)
    return alt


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
