"""Everything that differs between operating systems, picked here once."""
import sys

if sys.platform == "win32":
    from .system_windows import *
elif sys.platform == "linux":
    from .system_linux import *
else:
    sys.exit("Only Windows and Linux are supported.")
