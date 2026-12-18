"""Direct questions to the operating system. Both files offer the same functions."""
from .host import MAC

if MAC:
    from .native_mac import *       # noqa: F401,F403
else:
    from .native_win import *       # noqa: F401,F403
