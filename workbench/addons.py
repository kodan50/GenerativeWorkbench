"""Add-ons: a Python environment that ANOTHER program asks for and then runs its own code in, with the model files it needs.

The workbench does not know what an add-on does. The program ships a description file and a locked package
list; the workbench makes a private environment from them and says where its Python is. So a program can get
what it needs without the workbench's catalogs having to list it.

    name = "mytool"                  # lower case, digits, - and _
    title = "My tool"
    python = "3.12"                  # downloaded if this computer does not have it
    packages = "requirements.lock"   # next to this file: name==version with --hash=sha256:...
    imports = ["mypackage"]          # optional: must import, or the add-on does not count as installed

    [[files]]                        # optional, any number: a model file to fetch
    repo = "owner/name"              # on huggingface.co
    path = "folder/model.safetensors"
    revision = "<40 hex digits>"
    sha256 = "<64 hex digits>"
    bytes = 123
    to = "sd15/model.safetensors"    # where it appears, under Addons/<name>/files/
    group = "extra"                  # optional: only fetched with  --with extra

Files are data only (.safetensors, .json, .txt: nothing that can run code), from huggingface.co only, each
pinned to one revision and checked by SHA-256. They are kept in cache/ like the catalog's models.

Installing packages runs other people's code, so: the description is a file on this computer (never a web
address), every package is pinned by version and checksum, comes ready-built from PyPI (nothing is compiled,
no other index, no URL), and `addon add` only shows the list unless --yes is given.
"""
import hashlib
import json
import re
import shutil
import subprocess
import tomllib
import urllib.parse
from pathlib import Path

from . import apps, catalog, install, packed
from .common import CACHE, ROOT, Problem, say

FOLDER = "Addons"
INDEX = "https://pypi.org/simple"
NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
MODULE = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")
REQUIREMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9._+!]+"
                         r"(\s*;(?:(?!\s--)[^@])*)?"                  # a marker, such as ; sys_platform == 'win32'
                         r"(\s+--hash=sha256:[0-9a-f]{64})+")


def requirements(text):
    """The locked requirements of a package list. Anything that is not a pinned, checksummed package is refused."""
    found = []
    for line in re.sub(r"\\\r?\n", " ", text).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if not REQUIREMENT.fullmatch(line):
            raise Problem(f"not a pinned package with a checksum: {line[:120]}\n"
                          "Make the list with: uv pip compile --generate-hashes --universal")
        found.append(line.split()[0].split(";")[0])
    if not found:
        raise Problem("the package list is empty.")
    return found


DATA = (".safetensors", ".json", ".txt")
SHAPES = {"repo": r"[A-Za-z0-9][\w.-]*/[A-Za-z0-9][\w.-]*", "revision": r"[0-9a-f]{40}", "sha256": r"[0-9a-f]{64}"}


def _inside(path):
    """A relative path of a data file that cannot leave its folder."""
    parts = path.split("/") if isinstance(path, str) else [""]
    return (all(p not in ("", ".", "..") and not re.search(r'[\\:*?"<>|\x00-\x1f]', p) for p in parts)
            and parts[-1].lower().endswith(DATA))


def model_files(listed):
    """The checked [[files]] of a description."""
    found = []
    for entry in listed if isinstance(listed, list) else [None]:
        if not (isinstance(entry, dict)
                and all(isinstance(entry.get(k), str) and re.fullmatch(v, entry[k]) for k, v in SHAPES.items())
                and _inside(entry.get("path")) and _inside(entry.get("to"))
                and isinstance(entry.get("bytes"), int) and entry["bytes"] > 0
                and NAME.fullmatch(str(entry.get("group", "base")))):
            raise Problem(f"not a usable model file entry: {str(entry)[:200]}")
        found.append({k: entry[k] for k in ("repo", "path", "to", "revision", "sha256", "bytes")}
                     | {"group": entry.get("group", "")})
    return found


def read(path):
    """An add-on description, checked."""
    path = Path(path).expanduser().resolve()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        name, python, listed = data["name"], data["python"], data["packages"]
        lock = (path.parent / listed).read_text(encoding="utf-8").replace("\r\n", "\n")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Problem(f"{path} is not a usable add-on description: {error!r}")
    imports = data.get("imports", [])
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise Problem(f"add-on name {name!r}: use lower case letters, digits, - and _ (at most 40).")
    if not isinstance(python, str) or not re.fullmatch(r"3\.\d{1,2}", python):
        raise Problem(f"add-on python {python!r}: give a version such as \"3.12\".")
    if not isinstance(imports, list) or not all(isinstance(m, str) and MODULE.fullmatch(m) for m in imports):
        raise Problem("add-on imports: give a list of module names.")
    wanted = {"name": name, "title": str(data.get("title", name)), "python": python, "imports": imports,
              "packages": requirements(lock)}
    environment = hashlib.sha256(json.dumps([wanted, lock], sort_keys=True).encode()).hexdigest()
    files = model_files(data.get("files", []))
    digest = hashlib.sha256((environment + json.dumps(files, sort_keys=True)).encode()).hexdigest()
    return {**wanted, "lock": lock, "digest": digest, "environment": environment, "files": files}


def _selected(wanted, groups):
    """The files to have: those of no group, of the groups asked for, and of the groups had before."""
    known = {e["group"] for e in wanted["files"]} - {""}
    if set(groups) - known:
        raise Problem(f"{wanted['name']} has no file group {', '.join(sorted(set(groups) - known))}. "
                      f"It has: {', '.join(sorted(known)) or 'none'}")
    had = (record(wanted["name"]) or {}).get("groups", [])
    groups = sorted((set(groups) | set(had)) & known)
    return groups, [e for e in wanted["files"] if e["group"] in ("", *groups)]


def _cached(entry):
    return CACHE / "models" / entry["sha256"] / entry["to"].rsplit("/", 1)[-1]


def folder(name):
    if not NAME.fullmatch(name or ""):
        raise Problem(f"there is no add-on called {name!r}.", code="no_addon", name=name)
    return ROOT / FOLDER / name


def record(name):
    """What was installed under this name, or None."""
    try:
        return json.loads((folder(name) / ".installed").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def record_of(name):
    """The record of an installed add-on of this name; None for any other word, a model's name for one."""
    return record(name) if NAME.fullmatch(name) else None


def installed():
    top = ROOT / FOLDER
    names = sorted(p.name for p in top.iterdir() if NAME.fullmatch(p.name)) if top.is_dir() else []
    return [r for r in map(record, names) if r]


def python_of(name):
    """The add-on's Python, for a program about to use it: its model files are unpacked first if need be."""
    python = apps.python_in(folder(name) / "venv")
    if not record(name) or not python.exists():
        raise Problem(f"the add-on {name} is not installed. Run: workbench addon add <its description file>",
                      code="no_addon", name=name)
    recall(name)
    return python


# The model library (packed.py) keeps and compresses these files like the catalog's models.
NOTHING = {"files": {}, "models": {}, "apps": {}}   # a catalog with no models, for the library's functions


def _entry(name, file):
    """A model file of an add-on, shaped like a catalog's file entry."""
    return {"sha256": file["sha256"], "bytes": file["bytes"], "to": file["to"], "path": file["to"], "addon": name}


def library_entries():
    """The model files of every installed add-on."""
    return [_entry(r["name"], f) for r in installed() for f in r.get("model_files", [])]


def recall(name):
    """Have the add-on's model files in place, unpacking the compressed ones, and note that they are used."""
    entries = [e for e in library_entries() if e["addon"] == name]
    here = [e for e in entries if catalog.cached(e).is_file()]
    if here:
        packed.touch(here)   # first, so that a pack in progress leaves them alone
    for entry in entries:
        place = catalog.installed_path(NOTHING, entry)
        if catalog.packed(entry):
            packed.recall(NOTHING, entry)
        elif not place.exists() and catalog.cached(entry).is_file():
            install.link(catalog.cached(entry), place)
        if not place.exists():
            raise Problem(f"{place.name} of the add-on {name} is not here and could not be unpacked. "
                          "Run: workbench addon add <its description file> --yes")
    if entries:
        packed.touch(entries)


def plan(path, groups=()):
    """What `add` would do. "current": it is installed exactly like this already."""
    wanted = read(path)
    have = record(wanted["name"])
    groups, files = _selected(wanted, groups)
    top = folder(wanted["name"])
    current = (bool(have) and have.get("digest") == wanted["digest"] and have.get("groups", []) == groups
               and (not files or "model_files" in have)   # installed before the library knew of them: add them
               and all((top / "files" / e["to"]).exists() or catalog.packed(e) for e in files))
    return {**{k: wanted[k] for k in ("name", "title", "python", "packages", "imports")},
            "folder": str(top), "current": current, "groups": groups,
            "files": [{k: e[k] for k in ("to", "repo", "bytes", "group")} for e in files],
            "download_bytes": sum(e["bytes"] for e in files if not _cached(e).exists() and not catalog.packed(e))}


def add(path, groups=()):
    """Make the add-on's environment and fetch its files. Returns its record, with the path of its Python."""
    wanted = read(path)
    top = folder(wanted["name"])
    venv = top / "venv"
    groups, files = _selected(wanted, groups)
    have = record(wanted["name"]) or {}
    # An unchanged environment is left alone: the program asking for one more file group may be running in it.
    keep = have.get("environment") == wanted["environment"] and apps.python_in(venv).exists()
    (top / ".installed").unlink(missing_ok=True)   # until everything below has worked
    top.mkdir(parents=True, exist_ok=True)
    if not keep:
        _environment(wanted, top, venv)
    for entry in files:
        url = (f"https://huggingface.co/{entry['repo']}/resolve/{entry['revision']}/"
               + urllib.parse.quote(entry["path"]))
        if catalog.packed(entry):
            packed.recall(NOTHING, _entry(wanted["name"], entry))   # if the archive is damaged, download it
        install.download(url, _cached(entry), entry["sha256"])
        install.link(_cached(entry), top / "files" / entry["to"])
    done = {k: wanted[k] for k in ("name", "title", "python", "packages", "digest", "environment")} | {
        "groups": groups, "model_files": [{k: e[k] for k in ("to", "sha256", "bytes")} for e in files]}
    (top / ".installed").write_text(json.dumps(done, indent=2), encoding="utf-8")
    if files:
        packed.touch([_entry(wanted["name"], e) for e in files])
    return {**done, "path": str(apps.python_in(venv)), "files": str(top / "files")}


def _environment(wanted, top, venv):
    shutil.rmtree(venv, ignore_errors=True)
    (top / "requirements.lock").write_text(wanted["lock"], encoding="utf-8")
    say(f"  setting up Python {wanted['python']} for {wanted['title']}")
    apps._uv("venv", "--no-config", str(venv), "--python", wanted["python"], "--managed-python")
    python = apps.python_in(venv)
    # A relative path: uv splits some option values at spaces.
    apps._uv("pip", "sync", "--no-config", "--python", str(python), "--default-index", INDEX,
             "--require-hashes", "--only-binary", ":all:", (top / "requirements.lock").relative_to(ROOT).as_posix())
    if wanted["imports"]:
        done = subprocess.run([str(python), "-I", "-c", "import " + ", ".join(wanted["imports"])],
                              capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if done.returncode:
            last = (done.stderr.strip().splitlines() or ["no message"])[-1]
            raise Problem(f"the packages were installed but do not load: {last}")


def remove(name):
    top = folder(name)
    if not top.is_dir():
        raise Problem(f"there is no add-on called {name}.", code="no_addon", name=name)
    shutil.rmtree(top)
