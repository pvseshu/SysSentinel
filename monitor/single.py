"""One copy at a time. Opening the app again shows the one that runs; a newer build takes the place of an older one."""
from .host import MAC

if MAC:
    from .single_mac import WAIT, claim, listen         # noqa: F401
else:
    from .single_win import WAIT, claim, listen         # noqa: F401
