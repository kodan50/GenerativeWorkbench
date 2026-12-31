"""Where things are, and messages."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "cache"                 # downloads; survives uninstall
PICTURES = ROOT / "Creations" / "Images"   # what the web programs make; survives uninstall
STATE = CACHE / "running.json"         # servers this workbench started
MAX_MODEL_GB = 100                     # larger models are very large: not fetched or compressed unless named


class Problem(Exception):
    """Something to tell the user, without a Python traceback. `code` and `info` are for programs (they go into --json):
    code is a short word such as "too_small" or "not_installed"."""
    def __init__(self, message="", code=None, **info):
        super().__init__(message)
        if code is not None:
            from . import errors
            if not errors.known(code):
                raise ValueError(f"error code {code!r} is not in workbench/errors.py")
        self.code, self.info = code, info


def say(text="", end="\n"):
    """Progress and notes go to stderr, so that --json output stays clean."""
    print(text, end=end, file=sys.stderr, flush=True)


def words(text):
    """Split an options string into arguments. Text in quotes may hold spaces, and backslashes stay
    as they are, so --model "C:\\my models\\a b.safetensors" gives two arguments, on Linux too."""
    quoted = re.compile(r"\"([^\"]*)\"|'([^']*)'")
    out = []
    for word in re.findall(r"(?:\"[^\"]*\"|'[^']*'|\S)+", text):
        if re.search("[\"']", quoted.sub("", word)):
            raise Problem(f"a quote is not closed in: {text}")
        out.append(quoted.sub(lambda m: m[1] if m[1] is not None else m[2], word))
    return out
