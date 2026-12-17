"""Run wsl.exe / docker.exe without flashing a console window."""
from __future__ import annotations

import os
import subprocess

_ENV = dict(os.environ, WSL_UTF8="1")


class CommandError(Exception):
    pass


def run(args, stdin=None, timeout=5.0):
    """Return stdout as text. Raises CommandError with a readable reason."""
    feed = {"stdin": subprocess.DEVNULL} if stdin is None else {"input": stdin.encode()}
    try:
        p = subprocess.run(args, capture_output=True, timeout=timeout, env=_ENV,
                           creationflags=subprocess.CREATE_NO_WINDOW, **feed)
    except FileNotFoundError:
        raise CommandError(f"{args[0]} is not installed") from None
    except subprocess.TimeoutExpired:
        raise CommandError(f"{args[0]} did not answer within {timeout:.0f} seconds") from None
    out = p.stdout.decode("utf-8", "replace")
    if p.returncode:
        err = p.stderr.decode("utf-8", "replace").strip() or out.strip()
        raise CommandError(err.splitlines()[-1][:300] if err else f"{args[0]} failed (code {p.returncode})")
    return out
