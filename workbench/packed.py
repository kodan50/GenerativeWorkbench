"""The model library: downloaded models kept in compressed archives, with recovery data, and the copies in
the cache deleted once they have not been used for a while. A model that is wanted again is copied out; the
archive stays.

Archiving and deleting happen by themselves: after a start or stop, at most once a day, a background run at
low priority handles what has not been used for DAYS days. Every use is noted in cache/used.json, and what
was done in cache/usage.log.

Uses SmartPack (kodan50/SmartPack; a copy is in smartpack/, see its SOURCE.txt): one archive a family of models, in cache/packed/ or a folder of your
choice, each with PAR2 recovery files beside it. index.json there says which archive holds which file (a
copy stays in the cache). A file is deleted only after its archive passed a full test. A model has a second
name (a hard link) in its program's models folder; both names go, or nothing would be freed. Only files the
catalogs or installed add-ons name are touched (an add-on's files have their own archive, addon-<name>). Your own checkpoints are never touched.

Very large models (over common.MAX_MODEL_GB) are left as they are unless named: packing them takes many hours
and saves very little."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from . import catalog, common, install, system
from .common import MAX_MODEL_GB, Problem, say

DAYS = 30           # not used for this long: stale
RECOVERY = 5        # per cent of recovery data beside each archive
EVERY = 86400       # seconds between automatic runs
BUNDLED = common.ROOT / "smartpack"   # the copy that comes with the workbench
PAR2 = {"windows": ("https://github.com/animetosho/par2cmdline-turbo/releases/download/v1.5.0/par2cmdline-turbo-1.5.0-win-x64.zip",
                "873a6f25822415f432224cc6f734407ca2732004184e002960fc68ed1e99c5d7"),
        "linux": ("https://github.com/animetosho/par2cmdline-turbo/releases/download/v1.5.0/par2cmdline-turbo-1.5.0-linux-amd64.zip",
                "5a9f64386813456693c2ea1fb7649436fe7544bbdf97fd73b3483dfcc8aca464")}


def folder():
    """Where the archives are."""
    return Path(settings()["folder"] or catalog.CACHE / "packed")


def index():
    """{sha256: [archive's file name, name inside it]}: what has been archived and tested."""
    return _read("library.json")


def archive(entry):
    """The archive that holds this file, or None."""
    held = index().get(entry["sha256"])
    return folder() / held[0] if held else None


# The first pattern that fits a model's name decides its archive.
FAMILIES = (("sdxl", "sdxl|illustrious|animagine"), ("anima", "anima"), ("flux", "flux"), ("qwen-image", "qwen-image"),
            ("qwen", "qwen"), ("gemma", "gemma"), ("wan", "wan"))


def family(model):
    return next((name for name, pattern in FAMILIES if re.match(pattern, model)), model.split("-")[0])


def families(cat):
    """{sha256: family}. A file several models use goes with the first of them, so it is archived once."""
    found = {}
    for model in cat["models"]:
        for entry in catalog.files(cat, model).values():
            found.setdefault(entry["sha256"], family(model))
    for entry in _addon_entries():
        found.setdefault(entry["sha256"], f"addon-{entry['addon']}")
    return found


def _addon_entries():
    from . import addons   # it imports this module
    return addons.library_entries()


def _named(cat, names):
    """sha256 of the files of these models or add-ons."""
    extra = _addon_entries()
    return {e["sha256"] for n in names for e in
            (catalog.files(cat, n).values() if n in cat["models"] else [a for a in extra if a["addon"] == n])}


def _very_large(cat):
    """sha256 of the files that only very large models use (all of a model's files count towards its size)."""
    large, others = set(), set()
    for model in cat["models"]:
        files = {e["sha256"]: e["bytes"] for e in catalog.files(cat, model).values()}
        (large if sum(files.values()) > MAX_MODEL_GB * 1e9 else others).update(files)
    return large - others


# ------------------------------------------------------------------ what was used, and the settings
def _read(name):
    try:
        return json.loads((catalog.CACHE / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(name, data):
    catalog.CACHE.mkdir(parents=True, exist_ok=True)
    part = catalog.CACHE / f"{name}.{os.getpid()}"
    part.write_text(json.dumps(data), encoding="utf-8")
    part.replace(catalog.CACHE / name)


def settings():
    """{"auto": bool, "days": int, "ran": time of the last automatic run, "folder": of the archives ("": cache/packed)}"""
    return {"auto": True, "days": DAYS, "ran": 0, "folder": "", **_read("compress.json")}


def configure(**changes):
    with _locked():
        _write("compress.json", {**settings(), **changes})


@contextmanager
def _locked(name="used.lock", wait=True):
    """Held while the record of use is changed, and while files are removed or put back."""
    catalog.CACHE.mkdir(parents=True, exist_ok=True)
    with open(catalog.CACHE / name, "a+b") as f:
        got = system.lock_file(f, wait)
        yield got   # closing the file releases it


def log(what, name):
    catalog.CACHE.mkdir(parents=True, exist_ok=True)
    with open(catalog.CACHE / "usage.log", "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {what:10}  {name}\n")


def _used():
    """{sha256: when last used, "since": when this record began}"""
    used = _read("used.json")
    if "since" not in used:
        used["since"] = time.time()
        _write("used.json", used)
    return used


def touch(entries):
    """Note that these files were used now."""
    with _locked():
        used = _used()
        used.update({e["sha256"]: time.time() for e in entries})
        _write("used.json", used)
    for entry in entries:
        log("used", catalog.file_name(entry))


def last_used(entry, used):
    """Seconds since 1970. A file not used since the record began counts from then (or from its download, if later)."""
    return used.get(entry["sha256"]) or max(used["since"], catalog.cached(entry).stat().st_mtime)


# ------------------------------------------------------------------ SmartPack
def _packer():
    return BUNDLED / ("tensorpack.exe" if os.name == "nt" else "tensorpack")


def _own_choice():
    """A SmartPack set up by hand, which goes before the bundled one: WORKBENCH_SMARTPACK, or a build beside this folder."""
    beside = common.ROOT.parent / "SmartPack" / "build" / "smartpack"
    return os.environ.get("WORKBENCH_SMARTPACK") or (str(beside) if beside.is_file() else "")


def setup(par2=True):
    """What the bundled SmartPack still needs on this computer: par2 (downloaded, pinned), and on Linux its
    packer, built from source. Returns the names of what was added."""
    done = []
    if not (BUNDLED / "smartpack").is_file():
        return done
    if os.name != "nt":
        sources = [p for p in (BUNDLED / "src").rglob("*") if p.suffix in (".cpp", ".hpp")]
        if not _packer().is_file() or _packer().stat().st_mtime < max(p.stat().st_mtime for p in sources):
            compiler = shutil.which("g++") or shutil.which("clang++")
            if not compiler:
                raise Problem("a C++ compiler (g++) is needed to build SmartPack's packer.")
            say("Building SmartPack's packer ...")
            part = _packer().with_name("tensorpack.part")
            if subprocess.run([compiler, "-std=c++17", "-O3", "-pthread", f"-I{BUNDLED / 'src'}",
                               *(str(p) for p in sources if p.suffix == ".cpp"), "-o", str(part)],
                              stdout=sys.stderr).returncode:
                raise Problem("SmartPack's packer did not build; see the messages above.")
            part.replace(_packer())
            done.append("tensorpack")
    program = BUNDLED / ("par2.exe" if os.name == "nt" else "par2")
    if par2 and not program.is_file():
        url, checksum = PAR2[system.PLATFORM]
        archive_ = catalog.CACHE / "programs" / url.rsplit("/", 1)[-1]
        install.download(url, archive_, checksum)
        with tempfile.TemporaryDirectory(prefix=".par2-", dir=archive_.parent) as work:
            install.unpack(archive_, Path(work))
            shutil.move(Path(work) / program.name, program)
        program.chmod(0o755)
        done.append("par2")
    return done


def smartpack():
    """The command that runs SmartPack."""
    bundled = BUNDLED / "smartpack"
    found = _own_choice() or (str(bundled) if bundled.is_file() and _packer().is_file() else shutil.which("smartpack"))
    if not found or not Path(found).is_file():
        raise Problem("SmartPack was not found. Run: workbench compress --setup")
    direct = Path(found).suffix.lower() in (".cmd", ".bat", ".exe")
    return [found] if direct else [sys.executable, "-B", found]


def _run(*args):
    """Run SmartPack; its progress goes to stderr. Returns what it printed."""
    result = subprocess.run([*smartpack(), *map(str, args)], stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise Problem(f"SmartPack failed (exit status {result.returncode}).")
    return result.stdout


# ------------------------------------------------------------------ packing
def _entries(cat):
    """{sha256: [catalog file entries]}: the same file may be listed under more than one kind."""
    found = {}
    for entry in [*cat["files"].values(), *_addon_entries()]:
        found.setdefault(entry["sha256"], []).append(entry)
    return found


def _links(cat, entries):
    """The names in the programs' folders that are the cached file itself."""
    source = catalog.cached(entries[0])
    paths = dict.fromkeys(catalog.installed_path(cat, e) for e in entries)
    return [p for p in paths if p.exists() and os.path.samefile(p, source)]


def _folders(cat, app):
    """The folders a program reads models from."""
    settings_ = cat["apps"][app]
    return [catalog.ROOT / f for f in (f"{settings_['folder']}/models", *settings_.get("pick", []))]


def _read_by(cat, app, entry):
    return any(catalog.installed_path(cat, entry).is_relative_to(f) for f in _folders(cat, app))


def _held(cat, running):
    """sha256 of every file a running server may be using."""
    held = set()
    for server in running:
        for name in (server.get("model"), server.get("backend_model")):
            if name in cat["models"]:
                held |= {e["sha256"] for e in catalog.files(cat, name).values()}
            elif name in cat["apps"]:
                held |= {e["sha256"] for e in cat["files"].values() if _read_by(cat, name, e)}
    return held


def candidates(cat, running, days=DAYS, names=()):
    """(candidates, skipped): files in the cache that may be deleted once archived. running: servers.running().
    names: only these models' files, however recently used."""
    held = _held(cat, running)
    with _locked():
        used = _used()
    wanted = _named(cat, names)
    large = set() if names else _very_large(cat) - set(index())
    now = time.time()
    found, skipped = [], []
    for sha, entries in _entries(cat).items():
        source = next((catalog.cached(e) for e in entries if catalog.cached(e).is_file()), None)
        if not source or (names and sha not in wanted):
            continue
        entry = next(e for e in entries if catalog.cached(e) == source)
        entries = [entry, *(e for e in entries if e is not entry)]
        idle = (now - last_used(entry, used)) / 86400
        row = {"file": source.name, "sha256": sha, "bytes": source.stat().st_size, "days_unused": int(idle)}
        why = ("a running server uses it" if sha in held
               else f"over {MAX_MODEL_GB} GB, so it is not archived" if sha in large
               else f"used {int(idle)} day(s) ago" if not names and idle < days
               else "something else also links to it, so no space would be freed" if source.stat().st_nlink > 1 + len(_links(cat, entries))
               else "")
        if why:
            skipped.append({**row, "why": why})
        else:
            found.append({**row, "entries": entries})
    return sorted(found, key=lambda r: -r["bytes"]), skipped


def unarchived(cat, names=()):
    """{family: [cached file]} still to be put in an archive (names: only these models' files).
    Very large models only when named."""
    held, group = index(), families(cat)
    wanted = _named(cat, names)
    large = set() if names else _very_large(cat)
    found = {}
    for sha, entries in _entries(cat).items():
        source = next((catalog.cached(e) for e in entries if catalog.cached(e).is_file()), None)
        if not source or sha in large or (names and sha not in wanted) or (sha in held and (folder() / held[sha][0]).is_file()):
            continue
        found.setdefault(group.get(sha, "other"), []).append(source)
    return {name: sorted(files) for name, files in sorted(found.items())}


def add(name, sources):
    """Put these cached files in the family's archive, renew its recovery data and test it. Only then are
    they recorded, and only recorded files are ever deleted."""
    if not _own_choice():
        setup()
    dest = folder() / f"{name}.smpk"
    dest.parent.mkdir(parents=True, exist_ok=True)
    size = sum(s.stat().st_size for s in sources)
    old = dest.stat().st_size if dest.is_file() else 0
    needed = 2 * size + (size + old) * RECOVERY // 100
    if shutil.disk_usage(dest.parent).free < needed:
        raise Problem(f"not enough disk space to archive the {name} family safely: {needed / 1e9:.1f} GB needed in {dest.parent}.")
    with _locked("library.lock", wait=False) as got:
        if not got:
            raise Problem("another run is writing an archive. Try again when it is done.")
        folders = [s.parent for s in sources]   # given the folder, each file is stored as <sha256>/<name>
        if dest.is_file():
            _run("a", dest, *folders)
            if not Path(f"{dest}.par2").is_file():   # its recovery files were moved away
                _run("protect", dest, "--recovery", RECOVERY)
        else:
            _run("c", "--recovery", RECOVERY, dest, *folders)
        _run("t", dest)
        held = index()
        held.update({s.parent.name: [dest.name, f"{s.parent.name}/{s.name}"] for s in sources})
        _write("library.json", held)
        shutil.copyfile(catalog.CACHE / "library.json", dest.parent / "index.json")
    for source in sources:
        log("archived", source.name)


def delete(cat, row, running=lambda: []):
    """Remove an archived file from the cache and the programs' folders. Returns bytes freed, or 0."""
    entries = row["entries"]
    source, dest = catalog.cached(entries[0]), archive(entries[0])
    if not dest or not dest.is_file():
        return 0
    with _locked():
        if row["sha256"] in _held(cat, running()):
            return 0
        links, removed = _links(cat, entries), []
        try:
            for path in (*links, source):
                path.unlink()
                removed.append(path)
        except OSError as error:   # a program has it open: put back what was removed
            if removed and source.exists():
                for path in removed:
                    install.link(source, path)
            raise Problem(f"{source.name} is in use and was left as it is ({error}).")
    log("deleted", source.name)
    return row["bytes"]


# ------------------------------------------------------------------ getting it back
def _place(cat, entry):
    """Give the cached file its names in the programs' folders again."""
    for other in _entries(cat).get(entry["sha256"], [entry]):
        place = catalog.installed_path(cat, other)
        if not place.exists():
            install.link(catalog.cached(entry), place)


def recall(cat, entry):
    """Copy the file out of its archive, if it is not in the cache. True if it is there afterwards. False if the
    archive is damaged, so that `install` downloads the file."""
    dest, held = catalog.cached(entry), index().get(entry["sha256"])
    if dest.is_file():
        if held:
            _place(cat, entry)
        return True
    if not held:
        return False
    packed = folder() / held[0]
    if not packed.is_file():
        say(f"{dest.name} is in {packed}, which is not there.")
        return False
    if not _own_choice():
        setup(par2=False)   # unpacking does not need it
    command = smartpack()   # a missing SmartPack is not a damaged archive: stop here
    say(f"Unpacking {dest.name} ...")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".recall-", dir=dest.parent) as work:
        result = subprocess.run([*command, "x", str(packed), work, "--only", held[1]], stdout=sys.stderr)
        made = Path(work) / held[1].rsplit("/", 1)[-1]   # another list may give the same file another name
        if result.returncode == 0 and made.is_file() and install.sha256(made) == entry["sha256"]:
            with _locked():
                made.replace(dest)
                _place(cat, entry)
            log("unpacked", dest.name)
            return True
    if result.returncode in (3, 4):   # SmartPack's "not a usable archive" and "data damaged"
        log("damaged", packed.name)
        say(f'{packed} is damaged. Repair it from its recovery files: "{sys.executable}" "{command[-1]}" repair "{packed}"')
        return False
    raise Problem(f"unpacking {dest.name} failed (exit status {result.returncode}); the archive is kept.")


def _bring(cat, entries, what):
    for entry in entries:
        if catalog.packed(entry) and not recall(cat, entry):
            raise Problem(f"{what} could not be unpacked. Run: workbench install {what}")
    used = [e for e in entries if catalog.cached(e).is_file()]
    if used:
        touch(used)


def ready(cat, name, own_model=False):
    """Before a server starts: note the use, and unpack what the model needs."""
    entries = list(catalog.files_needed(cat, name, own_model).values())
    with_cache = [e for e in entries if catalog.cached(e).is_file()]
    if with_cache:
        touch(with_cache)   # first, so that a pack in progress leaves them alone
    _bring(cat, entries, name)


def ready_app(cat, name):
    """Before a program that reads a models folder itself: it does not say which file it will use, so all of them."""
    _bring(cat, [e for e in cat["files"].values() if _read_by(cat, name, e)], name)


# ------------------------------------------------------------------ by itself
def auto(cat, running):
    """Archive and delete everything that has gone stale. running: a function giving servers.running()."""
    with _locked("auto.lock", wait=False) as got:
        if not got:
            return   # another run is at it
        chosen = settings()
        if chosen["folder"] and not folder().is_dir():
            return   # a server or drive that is not there just now
        found, _ = candidates(cat, running(), chosen["days"])
        stale = {r["sha256"] for r in found}
        for name, sources in unarchived(cat).items():
            sources = [s for s in sources if s.parent.name in stale]
            if not sources or not settings()["auto"]:
                continue
            try:
                add(name, sources)
            except (Problem, OSError) as error:
                log("failed", f"{name}: {error}")
        for row in candidates(cat, running(), chosen["days"])[0]:
            if not settings()["auto"]:
                return
            try:
                delete(cat, row, running)
            except (Problem, OSError) as error:
                log("failed", f"{row['file']}: {error}")


def trigger():
    """Start an automatic run in the background, if one is due. Never gets in the way of the command."""
    try:
        chosen = settings()
        if not chosen["auto"] or time.time() - chosen["ran"] < EVERY or not (catalog.CACHE / "models").is_dir():
            return
        smartpack()
        configure(ran=time.time())
        system.start_detached([sys.executable, "-B", "-m", "workbench", "compress", "--background"],
                              catalog.CACHE / "compress.log", common.ROOT)
    except (Problem, OSError):
        pass
