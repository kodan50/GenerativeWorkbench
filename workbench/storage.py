"""Big files on another drive. Muster's nodes.conf can name a folder for a computer (store=/path); this moves the folders
that fill a disk there and leaves a link where each one was, so every path the workbench uses still works.

The download cache and the programs' model folders move together: they share files through hard links, which cannot
cross drives. Linux only. Without a store= nothing is moved, and what was moved before stays where it is."""
import os
import shutil
from pathlib import Path

from . import catalog, cluster, servers, system
from .common import ROOT, Problem, say

CACHED = ("cache/models", "cache/user-models", "cache/user-loras")


def wanted():
    """Where this computer's big folders belong, inside the root folder Muster names for it, or None to leave them."""
    if system.PLATFORM != "linux" or not cluster.muster_command():
        return None
    try:
        said = cluster.call("store", timeout=30)
    except Problem:     # an older Muster has no such command
        return None
    if not said.get("store"):
        return None
    root = Path(said["store"])
    if said.get("available") is False:
        raise Problem(f"the folder Muster names for programs' files, {root}, is not there. Is that drive mounted?")
    if ROOT.resolve().is_relative_to(root.resolve()):
        return None     # everything is already under it
    if said.get("mode") == "require":
        raise Problem(f"Muster requires programs on this computer to keep their files in {root}, and the workbench is in {ROOT}. "
                      f"Install it inside that folder (from another computer: workbench remote start does), or: muster store NODE {root} --prefer")
    return root / "GenerativeWorkbench"


def folders(cat):
    """What is moved, as paths inside the workbench."""
    areas = [catalog.area(cat, kind) for kind in cat["kinds"]]
    areas += [ROOT / app["folder"] for app in cat["apps"].values()]
    return list(dict.fromkeys([*CACHED, *((a / "models").relative_to(ROOT).as_posix() for a in areas)]))


def check(cat):
    """Stop if a folder was moved to a drive that is not there now."""
    for name in folders(cat):
        here = ROOT / name
        if here.is_symlink() and not here.is_dir():
            raise Problem(f"{here} points to {os.readlink(here)}, which is not there. Is that drive mounted?")


def _copy(source, dest, copied):
    """Copy a folder's contents. Files that are one file here (hard links) stay one file there."""
    dest.mkdir(parents=True, exist_ok=True)
    for entry in os.scandir(source):
        here, there = Path(entry.path), dest / entry.name
        if entry.is_symlink():
            if not there.is_symlink():
                os.symlink(os.readlink(here), there)
            continue
        if entry.is_dir():
            _copy(here, there, copied)
            continue
        stat = entry.stat(follow_symlinks=False)
        key = (stat.st_dev, stat.st_ino)
        same = there.is_file() and there.stat().st_size == stat.st_size and int(there.stat().st_mtime) == int(stat.st_mtime)
        if key in copied:
            if not same:
                there.unlink(missing_ok=True)
                os.link(copied[key], there)
        elif not same:      # the same size and time: copied by an earlier try that did not finish
            if there.exists():
                raise Problem(f"{there} already exists and differs from {here}. Move one of them away, then try again.")
            part = there.with_name(there.name + ".moving")
            shutil.copy2(here, part)
            part.replace(there)
        copied[key] = there


def apply(cat, store=None):
    """Move the big folders to `store` (default: what Muster says). Returns the folders moved or linked now."""
    check(cat)
    store = store or wanted()
    if not store:
        return []
    todo = [name for name in folders(cat) if not (ROOT / name).is_symlink()]
    if not todo:
        return []
    if servers.running():
        say(f"NOTE: big files will move to {store} once no server is running (workbench stop, then workbench storage).")
        return []
    if not store.parent.is_dir():
        raise Problem(f"Muster says to keep big files in {store}, but {store.parent} is not there. Is that drive mounted?")
    old = [name for name in todo if (ROOT / name).is_dir()]
    try:
        store.mkdir(exist_ok=True)
        size = {s.st_ino: s.st_size for name in old for f in (ROOT / name).rglob("*") if not f.is_symlink() and f.is_file() for s in [f.stat()]}
        need, free = sum(size.values()), shutil.disk_usage(store).free
        if need > free:
            raise Problem(f"{store} has {free / 1e9:.1f} GB free; {need / 1e9:.1f} GB is to be moved there.")
        if need:
            say(f"Moving {need / 1e9:.1f} GB of models to {store} (once) ...")
        copied = {}
        for name in todo:
            if name in old:
                _copy(ROOT / name, store / name, copied)
            else:
                (store / name).mkdir(parents=True, exist_ok=True)
    except OSError as error:    # nothing has been removed yet
        raise Problem(f"could not move the models to {store}: {error}")
    for name in todo:
        here = ROOT / name
        if here.is_dir():
            shutil.rmtree(here)
        here.parent.mkdir(parents=True, exist_ok=True)
        system.link_folder(here, store / name)
    return todo


def where(cat):
    """[(folder, where it really is)] for the folders that exist."""
    return [(name, str((ROOT / name).resolve())) for name in folders(cat) if (ROOT / name).exists()]
