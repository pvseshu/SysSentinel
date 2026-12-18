"""Run wsl.exe, docker and the like without flashing a console window."""
from __future__ import annotations

import os
import shutil
import subprocess

from .host import MAC

_ENV = dict(os.environ, WSL_UTF8="1")
_HIDDEN = 0 if MAC else subprocess.CREATE_NO_WINDOW
if MAC:                                 # an app that was not started from a terminal does not know these folders
    _ENV["PATH"] = ":".join([_ENV.get("PATH", "/usr/bin:/bin"), "/usr/local/bin", "/opt/homebrew/bin",
                             os.path.expanduser("~/.docker/bin"), "/Applications/Docker.app/Contents/Resources/bin"])


def find(program):
    """The full path of a program, or None."""
    return shutil.which(program, path=_ENV.get("PATH"))


class CommandError(Exception):
    pass


def run(args, stdin=None, timeout=5.0, env=None):
    """Return stdout as text. Raises CommandError with a readable reason."""
    feed = {"stdin": subprocess.DEVNULL} if stdin is None else {"input": stdin.encode()}
    try:
        p = subprocess.run(args, capture_output=True, timeout=timeout, env={**_ENV, **(env or {})},
                           creationflags=_HIDDEN, **feed)
    except (FileNotFoundError, NotADirectoryError):
        raise CommandError(f"{args[0]} is not installed") from None
    except OSError as e:
        raise CommandError(f"{args[0]} could not be started: {e.strerror or e}") from None
    except subprocess.TimeoutExpired:
        raise CommandError(f"{args[0]} did not answer within {timeout:.0f} seconds") from None
    out = p.stdout.decode("utf-8", "replace")
    if p.returncode:
        err = p.stderr.decode("utf-8", "replace").strip() or out.strip()
        raise CommandError(err.splitlines()[-1][:300] if err else f"{args[0]} failed (code {p.returncode})")
    return out
