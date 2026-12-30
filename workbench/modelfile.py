"""Look inside a model file before using it. A download that stopped early or a copy that was cut short is common, and the image program
only says "data offsets out of bounds" after a long copy and a start. A .safetensors file starts with a header that says how long the
whole file must be, so this is a few milliseconds and no GPU."""
import json
import struct
from pathlib import Path

from .common import Problem

MB = 2 ** 20


def safetensors_size(path):
    """(bytes the header says the file must have, bytes it has), or None if this is not a .safetensors file we can read the header of.
    Raises ValueError when the header itself is unreadable."""
    path = Path(path)
    have = path.stat().st_size
    with open(path, "rb") as f:
        head = f.read(8)
        if len(head) < 8:
            raise ValueError("the file is shorter than its own header")
        length = struct.unpack("<Q", head)[0]
        if length > 100 * MB or 8 + length > have:
            raise ValueError("the header is cut off")
        try:
            table = json.loads(f.read(length))
        except ValueError:
            raise ValueError("the header cannot be read")
    ends = [v["data_offsets"][1] for k, v in table.items() if k != "__metadata__" and isinstance(v, dict) and "data_offsets" in v]
    return 8 + length + (max(ends) if ends else 0), have


def check(path):
    """Raise Problem(code="bad_file") if the file is visibly incomplete. Other kinds of file pass (we cannot tell)."""
    path = Path(path).expanduser()
    if path.suffix.lower() != ".safetensors" or not path.is_file():
        return
    name = path.name
    try:
        needs, have = safetensors_size(path)
    except ValueError as why:
        raise Problem(f"{name} is damaged or incomplete ({why}). Download it again.", code="bad_file", file=name, reason=str(why))
    except OSError:
        return
    if have < needs:
        raise Problem(f"{name} is incomplete: {have // MB:,} MB of {needs // MB:,} MB. Download it again.",
                      code="bad_file", file=name, have_mb=have // MB, needs_mb=needs // MB, reason="incomplete")
