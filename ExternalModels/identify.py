"""What is in a folder of models, and what GWB could run it with. Only reads: nothing is copied, imported or executed."""
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "ModelScanner")]

import modeltype                      # noqa: E402  reads a file's header and names its type
from workbench import catalog         # noqa: E402

CATALOG_NAME = {"SD 1.5": "sd15", "SDXL": "sdxl"}   # the GWB model that supplies the engine, VAE and settings
UNSAFE = (".ckpt", ".pt", ".pth", ".bin")           # pickle files can run code when loaded
# The folders of a diffusers layout: the same model as the single file, cut into pieces.
PIECES = {"unet", "transformer", "vae", "vae_encoder", "vae_decoder", "text_encoder", "text_encoder_2", "text_encoder_3"}


@dataclass
class Item:
    path: Path
    kind: str                  # "checkpoint", "lora" or "other"
    what: str                  # in words
    family: str | None = None
    model: str | None = None   # GWB's model to run it with; None: we cannot run it
    extra: str = ""            # settings this file needs instead of GWB's usual ones
    notes: list = field(default_factory=list)

    @property
    def size(self):
        return self.path.stat().st_size


def settings_for(name, meta):
    """(options, note) for a distilled model, which gives poor pictures with the usual step count."""
    says = f"{meta.get('modelspec.architecture', '')} {name}".lower()
    steps = re.search(r"(\d+)[-_ ]?steps?", name.lower())
    if "turbo" in says:
        return "--steps 4 --cfg-scale 1.0", "Turbo model: made for 1 to 4 steps."
    if "lcm" in says:
        return "--steps 6 --cfg-scale 1.5 --sampling-method lcm", "LCM model: made for few steps."
    if "lightning" in says or "hyper" in says:
        if steps:
            return f"--steps {steps[1]} --cfg-scale 1.0", f"Distilled model: the name says {steps[1]} steps."
        return "", "Looks like a distilled model: check its page for the step count."
    return "", None


def look_at(path):
    """One .safetensors file."""
    try:
        tensors, meta = modeltype.read_header(path)
        kind, _, notes = modeltype.classify(tensors, meta)
    except (OSError, ValueError, TypeError, RecursionError) as error:
        return Item(path, "other", f"damaged or incomplete: {modeltype.clean(error)}")
    item = Item(path, "other", kind, notes=list(notes))
    full = re.match(r"Full checkpoint, (.+?) \(", kind)
    lora = re.match(r"(?:LoRA|LoHa|LoKr) for (.+)", kind)
    if full:
        item.kind, item.family = "checkpoint", full[1]
    elif lora:
        item.kind, item.family = "lora", lora[1]
    item.model = CATALOG_NAME.get(item.family)
    if item.kind == "checkpoint":
        item.extra, note = settings_for(f"{path.parent.name} {path.name}", meta)
        if note:
            item.notes.append(note)
    return item


def licence(folder):
    """What the folder's model card says, or None. A file's own metadata is not trusted for this."""
    try:
        card = (folder / "README.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        card = ""
    front = re.match(r"\s*---\n(.*?)\n---", card, re.S)
    if front:
        for key in ("license_name", "license"):
            found = re.search(rf"^{key}:\s*(.+)$", front[1], re.M)
            if found:
                return modeltype.clean(found[1].strip().strip("'\""))
    if any(folder.glob("LICENSE*")):
        return "see the LICENSE file in the folder"
    return None


def scan(folder):
    """(items, things worth telling about the folder as a whole)"""
    folder = Path(folder)
    items, pieces, unsafe, other_formats = [], [], 0, 0
    for path in sorted(folder.rglob("*")):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix == ".safetensors":
            (pieces if path.parent.name in PIECES else items).append(path)
        elif suffix in UNSAFE:
            unsafe += 1
        elif suffix in (".gguf", ".onnx"):
            other_formats += 1
    items = [look_at(p) for p in items]
    notes = []
    if pieces and not any(i.kind == "checkpoint" for i in items):
        items += [look_at(p) for p in pieces]
        notes.append("Only separate parts were found (diffusers layout). This version needs a single-file checkpoint.")
    elif pieces:
        notes.append(f"{len(pieces)} files in unet/, vae/ and similar folders are not needed: a single-file checkpoint is here.")
    if unsafe:
        notes.append(f"{unsafe} .ckpt/.pt/.bin file(s) left alone: loading those can run code.")
    if other_formats:
        notes.append(f"{other_formats} .gguf/.onnx file(s) not handled yet.")
    said = licence(folder)
    notes.append(f"Licence (from the folder's model card): {said}" if said else
                 "No licence information here: check the model's page before using it.")
    order = {"checkpoint": 0, "lora": 1, "other": 2}
    return sorted(items, key=lambda i: (order[i.kind], i.model is None, i.size, i.path.name)), notes


def base_for(item, items):
    """The checkpoint a LoRA is applied to: one of the same family in the folder, else None (GWB's own)."""
    return next((i for i in items if i.kind == "checkpoint" and i.family == item.family), None)


def plan(cat, item, items, cpu=False):
    """What running this takes: {"install": args or None, "start": args, "download": [...], "warning": text}.
    None when we cannot run it."""
    if not item.model:
        return None
    base = item if item.kind == "checkpoint" else base_for(item, items)
    own = base is not None
    download = []
    if not catalog.program_path(cat, "image").exists():
        download.append("GWB's image engine")
    size = catalog.to_download(cat, item.model, own)
    if size:
        download.append(f"{size / 1e9:.1f} GB of model files")
    have = catalog.installed(cat, item.model, own)
    start = ["start", item.model]
    if base:
        start += ["--model-file", str(base.path)]
    if item.kind == "lora":
        start += ["--lora-dir", str(item.path.parent)]
    if base and base.extra:
        start.append(f"--extra={base.extra}")
    if cpu:
        start.append("--cpu")
    hw, needs = catalog.hardware(), catalog.model(cat, item.model)
    warning = ""
    if not cpu and needs["gpu_mb"] > hw["gpu_mb"] * 1.05:
        warning = (f"GWB expects {needs['gpu_mb']} MB of graphics memory and this computer has {hw['gpu_mb']} MB. "
                   "It may fail; the CPU option works but is slow.")
    install = None if have else ["install", item.model, *(["--own-model"] if own else [])]
    return {"install": install, "start": start, "download": download, "warning": warning, "base": base}


def describe(item, steps):
    """The text shown for one file."""
    lines = [item.path.name, f"{item.what}, {item.size / 1e9:.2f} GB", ""]
    if not steps:
        lines.append("Can run: not with this tool yet.")
    else:
        lines.append("Can run: yes, on GWB's image engine.")
        lines.append("Download first: " + (", ".join(steps["download"]) or "nothing"))
        if item.kind == "lora":
            base = steps["base"]
            lines.append(f"Used with: {base.path.name if base else 'GWB’s ' + item.model + ' model'}")
            lines.append(f"Add to your prompt: <lora:{item.path.stem}:1>")
        if steps["base"] and steps["base"].extra:
            lines.append(f"Settings: {steps['base'].extra}")
        if steps["warning"]:
            lines += ["", "Warning: " + steps["warning"]]
    return "\n".join(lines + ([""] + item.notes if item.notes else []))


def main(folder):
    """A text listing, for use without the window."""
    cat = catalog.load()
    items, notes = scan(folder)
    for item in items:
        print(describe(item, plan(cat, item, items)), end="\n\n")
    print("\n".join(notes))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: identify.py FOLDER")
    sys.stdout.reconfigure(errors="replace")
    main(sys.argv[1])
