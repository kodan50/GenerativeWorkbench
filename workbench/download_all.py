"""`workbench download-all`: fetch what the workbench can fetch, to keep or back up.

Models are downloaded into cache/ only (not installed: `install` or `start` then uses them without downloading again).
Programs can only be fetched by installing them. What is here already, compressed or not, is skipped, and one thing
that fails does not stop the rest, so the same command can be run again until nothing is left.
"""
import shutil

from . import addons, agents, apps, catalog, install
from .common import CACHE, ROOT, Problem, say

MAX_MODEL_GB = 100          # by default the very large text models are left out
PROGRAMS_BYTES = 30e9       # a rough allowance: the programs with web pages bring several GB of Python packages each
ADDON = ROOT / "ModelScanner" / "triggerscan" / "addon.toml"


def _size(cat, name):
    return sum(e["bytes"] for e in {e["sha256"]: e for e in catalog.files(cat, name).values()}.values())


def chosen_models(cat, wanted=(), max_gb=MAX_MODEL_GB):
    """(names to have, names left out for their size). wanted: model names or kinds; none means all."""
    unknown = [w for w in wanted if w not in cat["models"] and w not in cat["kinds"]]
    if unknown:
        raise Problem(f"not a model or a kind of model: {', '.join(unknown)}. See: workbench list")
    take, left = [], []
    for name, model in cat["models"].items():
        if wanted and name not in wanted and model["kind"] not in wanted:
            continue
        # a model asked for by name is taken whatever its size
        (take if name in wanted or not max_gb or _size(cat, name) <= max_gb * 1e9 else left).append(name)
    return take, left


def missing_files(cat, names):
    """[(model, file entry)] still to download, each file once."""
    found = {}
    for name in names:
        for entry in catalog.files(cat, name).values():
            if not catalog.cached(entry).exists() and not catalog.packed(entry):
                found.setdefault(entry["sha256"], (name, entry))
    return list(found.values())


def missing_programs(cat):
    """[(title, how to get it)] for every program not installed here."""
    found = []
    for kind, settings in cat["kinds"].items():
        if not catalog.program_path(cat, kind).exists():
            found.append((f"{settings['program']['name']} ({kind})", lambda kind=kind: install.install_program(cat, kind)))
    for name, app in cat["apps"].items():
        if not apps.installed(cat, name):
            found.append((app["title"], lambda name=name: apps.install_app(cat, name)))
    for name, agent in cat["agents"].items():
        if not agents.installed(cat, name):
            found.append((agent["title"], lambda name=name: agents.install_agent(cat, name)))
    if ADDON.exists():
        groups = sorted({f["group"] for f in addons.read(ADDON)["files"]} - {""})
        if not addons.plan(ADDON, groups)["current"]:
            found.append(("trigger-word scan", lambda: addons.add(ADDON, groups)))
    return found


def run(cat, wanted=(), max_gb=MAX_MODEL_GB, programs=True, yes=False):
    """(data, text). Without yes: only what would be fetched."""
    names, left = chosen_models(cat, wanted, max_gb)
    files = missing_files(cat, names)
    extra = missing_programs(cat) if programs and not wanted else []
    bytes_ = sum(e["bytes"] for _, e in files)
    need = bytes_ + (PROGRAMS_BYTES if extra else 0)
    free = shutil.disk_usage(CACHE if CACHE.exists() else ROOT).free
    data = {"models": names, "left_out": left, "files": len(files), "download_bytes": bytes_,
            "programs": [title for title, _ in extra], "free_bytes": free, "done": False}

    sizes = {}
    for name, entry in files:
        sizes[name] = sizes.get(name, 0) + entry["bytes"]
    lines = [f"  {s / 1e9:8.1f} GB  {n}" for n, s in sizes.items()]
    lines += [f"  program      {title}" for title in data["programs"]]
    if left:
        lines.append(f"Left out, larger than {max_gb:g} GB (--max-model 0 takes all): {', '.join(left)}")
    lines.append(f"To download: {bytes_ / 1e9:.1f} GB of models" + (f" and about {PROGRAMS_BYTES / 1e9:.0f} GB "
                 "for programs" if extra else "") + f". Free here: {free / 1e9:.0f} GB.")
    listed = "\n".join(lines)
    if not files and not extra:
        return {**data, "done": True, "failed": []}, f"{listed}\nEverything chosen is here already."
    if not yes:
        return data, f"{listed}\nRun again with --yes to do it. It can be stopped and run again."
    if need > free:
        raise Problem(f"not enough disk space: about {need / 1e9:.0f} GB needed, {free / 1e9:.0f} GB free.")

    say(listed)
    failed = []
    steps = [(title, get) for title, get in extra]
    for name, entry in files:
        url = f"https://huggingface.co/{entry['repo']}/resolve/{entry['revision']}/{entry['path']}"
        steps.append((f"{name}: {catalog.file_name(entry)}",
                      lambda url=url, entry=entry: install.download(url, catalog.cached(entry), entry["sha256"])))
    for number, (title, get) in enumerate(steps, 1):
        say(f"[{number} of {len(steps)}] {title}")
        try:
            get()
        except (Problem, OSError) as problem:
            say(f"  failed: {problem}")
            failed.append(f"{title}: {problem}")
    text = "Done." if not failed else "Not everything worked:\n" + "\n".join(f"  {f}" for f in failed)
    return {**data, "done": True, "failed": failed}, text
