"""Header-only Safetensors access (standard library only)."""

import json
import struct
from array import array

MAX_HEADER_SIZE = 64 * 1024 * 1024
_ITEM_SIZE = {"F64": 8, "F32": 4, "F16": 2, "BF16": 2}


def read_header(path):
    """Return (metadata, tensors, data_offset) without reading tensor data."""
    with open(path, "rb") as f:
        size_data = f.read(8)
        if len(size_data) != 8:
            raise ValueError("Invalid or truncated Safetensors header")
        size = struct.unpack("<Q", size_data)[0]
        if size <= 0 or size > MAX_HEADER_SIZE:
            raise ValueError(f"Invalid header size: {size:,} bytes")
        data = f.read(size)
        if len(data) != size:
            raise ValueError("Incomplete Safetensors header")

    header = json.loads(data)
    if not isinstance(header, dict):
        raise ValueError("Unexpected header format")

    metadata = header.pop("__metadata__", None) or {}
    if not isinstance(metadata, dict):
        raise ValueError("Unexpected __metadata__ format")
    if not all(isinstance(v, dict) and isinstance(v.get("shape"), list)
               for v in header.values()):
        raise ValueError("Malformed tensor entry in header")
    return metadata, header, 8 + size


def read_rows(path, info, data_offset, rows):
    """Read selected rows of a 2-D float tensor, seeking to each one."""
    dtype = info.get("dtype")
    if dtype not in _ITEM_SIZE or len(info["shape"]) != 2:
        raise ValueError(f"Cannot read rows from {dtype} {info['shape']}")
    count, width = info["shape"]
    row_bytes = width * _ITEM_SIZE[dtype]
    start = data_offset + info["data_offsets"][0]

    result = {}
    with open(path, "rb") as f:
        for row in rows:
            if not 0 <= row < count:
                raise ValueError(f"Row {row} is outside the tensor")
            f.seek(start + row * row_bytes)
            raw = f.read(row_bytes)
            if len(raw) != row_bytes:
                raise ValueError("Truncated tensor data")
            result[row] = _decode(raw, dtype, width)
    return result


def _decode(raw, dtype, width):
    if dtype == "BF16":
        # BF16 is the upper half of a little-endian F32.
        wide = bytearray(width * 4)
        wide[2::4] = raw[0::2]
        wide[3::4] = raw[1::2]
        raw, dtype = bytes(wide), "F32"
    code = {"F64": "d", "F32": "f", "F16": "e"}[dtype]
    return array("d", struct.unpack(f"<{width}{code}", raw))
