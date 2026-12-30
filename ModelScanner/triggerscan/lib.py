"""Where things are, and reading a LoRA file's header."""
import json
import os
import struct
from pathlib import Path

os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")   # only its tokenizer is used, without PyTorch

ROOT = Path(__file__).resolve().parent
WORKBENCH = ROOT.parents[1]
ADDON = "triggerscan"
FILES = WORKBENCH / "Addons" / ADDON / "files"   # models, fetched by the workbench (addon.toml)
SD15, SDXL = FILES / "sd15", FILES / "sdxl"
CHECKPOINT = SD15 / "v1-5-pruned-emaonly-fp16.safetensors"   # text encoder and UNet for the scan; also draws
REFS = FILES / "refs"                            # comparison LoRAs
OUT = ROOT / "out"


def header(path):
    with open(path, "rb") as f:
        size = struct.unpack("<Q", f.read(8))[0]
        if size > 100 * 1024 * 1024:
            raise ValueError("not a safetensors file")
        return json.loads(f.read(size))
