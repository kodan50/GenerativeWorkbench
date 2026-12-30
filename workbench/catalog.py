"""Reads the catalogs and decides what fits this computer."""
import os
import json
import tomllib
from pathlib import Path

from . import ram, system
from .common import CACHE, ROOT, Problem


def load():
    """All catalogs together: {"kinds": ..., "models": ..., "files": ...}."""
    with open(ROOT / "catalogs" / "apps.toml", "rb") as f:
        programs = tomllib.load(f)
    cat = {"kinds": {}, "models": {}, "files": {}, "apps": programs["apps"], "agents": programs.get("agents", {})}
    for path in sorted((ROOT / "catalogs").glob("*.toml")):   # image, video, vision
        with open(path, "rb") as f:
            data = tomllib.load(f)
        if "kind" not in data:   # apps.toml, read above
            continue
        kind = data["kind"]["name"]
        cat["kinds"][kind] = {**data["kind"], "program": data["program"]}
        for name, entry in data["files"].items():
            cat["files"][f"{kind}/{name}"] = {**entry, "kind": kind}
        for name, entry in data["models"].items():
            cat["models"][name] = {**entry, "kind": kind}
    return cat


def model(cat, name):
    if name not in cat["models"]:
        raise Problem(f"unknown model '{name}'. Known: {', '.join(cat['models'])}")
    return cat["models"][name]


def of_kind(cat, kind):
    """Model names of one kind, smallest first."""
    return sorted((n for n, m in cat["models"].items() if m["kind"] == kind), key=lambda n: cat["models"][n]["rank"])


def area(cat, kind):
    return ROOT / cat["kinds"][kind]["folder"]


BACKENDS = CACHE / "backends.json"     # {kind: "cuda"}: which build of a program this computer was told to use


def backend(kind):
    """"cuda" if this computer was switched to the CUDA build of this kind's program, else "" (the usual build).
    WORKBENCH_<KIND>_BACKEND overrides it for one command, which is how `tune` tries a build before switching to it."""
    given = os.environ.get(f"WORKBENCH_{kind.upper()}_BACKEND")
    if given is not None:
        return "cuda" if given == "cuda" else ""
    try:
        return "cuda" if json.loads(BACKENDS.read_text(encoding="utf-8")).get(kind) == "cuda" else ""
    except (OSError, ValueError, AttributeError):
        return ""


def set_backend(kind, choice):
    try:
        chosen = json.loads(BACKENDS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        chosen = {}
    chosen.pop(kind, None)
    if choice == "cuda":
        chosen[kind] = "cuda"
    BACKENDS.parent.mkdir(parents=True, exist_ok=True)
    BACKENDS.write_text(json.dumps(chosen), encoding="utf-8")


def program_path(cat, kind):
    """A CUDA build that was switched to sits beside the usual one, so that neither replaces the other."""
    program = cat["kinds"][kind]["program"]
    folder = program["name"] + ("-cuda" if "cuda" in program and backend(kind) == "cuda" else "")
    return area(cat, kind) / folder / (program["executable"] + system.EXE)


def file_name(entry):
    return entry.get("save_as", entry["path"].rsplit("/", 1)[-1])


def files(cat, name):
    """{program option: file entry}. The later parts of a split file ('more') are listed as
    'model+2' and so on: they are downloaded and sit beside the first, which is the one the program is given."""
    entry = model(cat, name)
    named = {**entry["files"], **{f"model+{i}": key for i, key in enumerate(entry.get("more", []), 2)}}
    return {option: cat["files"][f"{entry['kind']}/{key}"] for option, key in named.items()}


def cached(entry):
    return CACHE / "models" / entry["sha256"] / file_name(entry)


def installed_path(cat, entry):
    if "addon" in entry:    # a file an add-on asked for (addons.library_entries), not one of a catalog
        return ROOT / "Addons" / entry["addon"] / "files" / entry["to"]
    return area(cat, entry["kind"]) / "models" / entry["folder"] / file_name(entry)


def packed(entry):
    """True if the file is in an archive of the model library (packed.py) that can be reached."""
    try:
        held = json.loads((CACHE / "library.json").read_text(encoding="utf-8")).get(entry["sha256"])
        chosen = CACHE / "compress.json"
        folder = json.loads(chosen.read_text(encoding="utf-8")).get("folder") if chosen.is_file() else ""
    except (OSError, ValueError):
        return False
    return bool(held) and (Path(folder or CACHE / "packed") / held[0]).is_file()


def files_needed(cat, name, own_model=False):
    """files(), less the model file itself when the caller brings their own checkpoint (--model-file): the VAE and the rest
    are still the catalog's. Image and video models only."""
    wanted = files(cat, name)
    if not own_model or model(cat, name)["kind"] not in ("image", "video"):
        return wanted
    slot = next((s for s in ("model", "diffusion-model") if s in wanted), None)
    return {option: e for option, e in wanted.items() if not slot or (option != slot and not option.startswith(slot + "+"))}


def installed(cat, name, own_model=False):
    return (program_path(cat, model(cat, name)["kind"]).exists()
            and all(installed_path(cat, e).exists() or packed(e) for e in files_needed(cat, name, own_model).values()))


def to_download(cat, name, own_model=False):
    return sum(e["bytes"] for e in files_needed(cat, name, own_model).values() if not cached(e).exists() and not packed(e))


def fits(cat, gpu_mb, ram_mb, text_gpu_mb=None):
    """{model: 'recommended' | 'fits' | 'slower' | 'too big'}, with one recommendation for each kind.
    text_gpu_mb: card memory for text models, when they are split across several cards."""
    result = {}
    for kind in cat["kinds"]:
        names = of_kind(cat, kind)
        card = text_gpu_mb if kind == "text" and text_gpu_mb else gpu_mb
        # A card sold as 8 GB reports a little less, so allow 5 %.
        enough_ram = [n for n in names if cat["models"][n]["ram_mb"] <= ram_mb * 1.05]
        ok = [n for n in enough_ram if cat["models"][n]["gpu_mb"] <= card * 1.05]
        # "slower": the card holds only part of it, and it has been seen to work that way.
        slow = [n for n in enough_ram if cat["models"][n].get("slower_gpu_mb", float("inf")) <= card * 1.05]
        best = [n for n in ok if not cat["models"][n].get("never_recommend")]
        for n in names:
            result[n] = ("recommended" if best and n == best[-1] else "fits" if n in ok
                         else "slower" if n in slow else "too big")
    return result


def recommended(cat, kind):
    hw = hardware()
    fit = fits(cat, hw["gpu_mb"], hw["ram_mb"], hw["text_gpu_mb"])
    name = next((n for n in of_kind(cat, kind) if fit[n] == "recommended"), None)
    if not name:
        raise Problem(f"no {kind} model fits this computer.")
    return name


def hardware():
    cards = system.graphics_cards()
    return {"ram_mb": system.ram_mb(), "cards": [{"name": n, "memory_mb": m} for n, m in cards],
            "gpu_mb": max((m for _, m in cards), default=0),
            "text_gpu_mb": sum(m for _, m in cards) if ram.all_cards() else None}
