"""Download (resumable, checksummed), install and uninstall."""
import hashlib
import http.client
import os
import shutil
import subprocess
import tarfile
import time
import urllib.error
import urllib.request
import zipfile

from . import catalog, system
from .common import CACHE, Problem, say


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


# A connection now and then crawls although the next one is fast. Since a download can continue
# where it stopped, reconnecting costs next to nothing.
SLOW = 3_000_000      # bytes a second
WINDOW = 30           # seconds over which the speed is judged
RECONNECTS = 5        # for slowness; after that the connection really is slow


def download(url, dest, checksum):
    """Fetch url to dest. A download that stops or crawls continues where it was."""
    if dest.exists():
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    slow = broken = 0
    while True:
        before = part.stat().st_size if part.exists() else 0
        try:
            outcome = _fetch(url, part, dest.name, may_reconnect=slow < RECONNECTS)
        except urllib.error.HTTPError as error:
            if error.code != 416:   # 416: the .part file is already complete
                raise Problem(f"download of {dest.name} failed: {error}")
            outcome = "done"
        except (OSError, http.client.HTTPException) as error:
            outcome = str(error) or type(error).__name__
        if outcome == "done":
            break
        if outcome == "slow":
            slow += 1
            say("    very slow; reconnecting")
            continue
        # Count failures in a row only: a long download may be interrupted many times.
        broken = 1 if part.exists() and part.stat().st_size > before else broken + 1
        if broken > 3:
            raise Problem(f"download of {dest.name} stopped: {outcome}. Run the same command again to continue.")
        say(f"    interrupted ({outcome}); trying again")
        time.sleep(broken * 2)
    if sha256(part) != checksum:
        part.unlink()
        raise Problem(f"{dest.name} was corrupt and has been removed. Run the same command again.")
    part.replace(dest)


def _fetch(url, part, name, may_reconnect):
    """One connection. Returns 'done', 'slow', or why it ended early."""
    have = part.stat().st_size if part.exists() else 0
    headers = {"User-Agent": "workbench"}
    if have:
        headers["Range"] = f"bytes={have}-"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:
        resumed = response.status == 206
        if not resumed:   # the server is sending the whole file
            have = 0
        length = int(response.headers.get("Content-Length", 0))
        total = have + length
        can_resume = resumed or response.headers.get("Accept-Ranges") == "bytes"
        say(f"  downloading {name}" + (f" (continuing at {have / 1e9:.1f} GB)" if have else ""))
        shown = have * 10 // total if total else 0
        since, at = time.monotonic(), have
        with open(part, "ab" if have else "wb") as out:
            while block := response.read(1 << 20):
                out.write(block)
                have += len(block)
                tenth = have * 10 // total if total else 0
                if tenth > shown:
                    shown = tenth
                    say(f"    {tenth * 10}% of {total / 1e9:.2f} GB")
                now = time.monotonic()
                if now - since >= WINDOW:
                    crawling = (have - at) / (now - since) < SLOW
                    # Not worth it near the end, and pointless if it would start over.
                    if crawling and may_reconnect and can_resume and total - have > 100_000_000:
                        return "slow"
                    since, at = now, have
    if length and have < total:
        return "the connection closed early"
    return "done"


def link(source, dest):
    """A hard link (no extra space, no admin rights); a copy if the disks differ."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.unlink(missing_ok=True)
    try:
        os.link(source, dest)
    except OSError:
        shutil.copy2(source, dest)


def unpack(archive, folder):
    if archive.name.endswith((".tar.gz", ".tgz", ".tar.xz")):
        with tarfile.open(archive) as t:
            t.extractall(folder, filter="data")
    else:
        with zipfile.ZipFile(archive) as z:
            z.extractall(folder)
    inside = list(folder.iterdir())
    if len(inside) == 1 and inside[0].is_dir():   # everything was in one subfolder
        for item in list(inside[0].iterdir()):
            item.rename(folder / item.name)
        inside[0].rmdir()


def install_program(cat, kind):
    program = catalog.program_path(cat, kind)
    if program.exists():
        return
    settings, cuda = build_plan(cat["kinds"][kind]["program"], catalog.backend(kind) == "cuda")
    if settings:
        build_program(settings, program, cuda)
        return
    pin = cat["kinds"][kind]["program"][system.PLATFORM]
    archive = CACHE / "programs" / pin["url"].rsplit("/", 1)[-1]
    download(pin["url"], archive, pin["sha256"])
    unpack(archive, program.parent)
    program.chmod(0o755)   # zip files do not keep this; no effect on Windows
    say(f"  installed {cat['kinds'][kind]['program']['name']}")


def build_plan(program, want_cuda=False):
    """(settings, cuda) when the program is compiled here, or (None, False) when it is downloaded.
    Compiled: programs with only a source (MusicGen), and, where CUDA is chosen, those that have a
    CUDA source as well as a download."""
    cuda = want_cuda or system.build_backend() == "cuda"
    if "source" in program:
        return ({**program, "cmake": program["cmake_cuda"]}, True) if cuda and "cmake_cuda" in program else (program, False)
    if cuda and "cuda" in program:
        return {"name": program["name"], **program["cuda"]}, True
    return None, False


def build_frontend(tools, folder, log):
    """Turn the web page's source in folder into dist/gen_index_html.h, which the server includes."""
    made = {}
    for key in ("node", "pnpm"):
        url, checksum = tools[key + "_url"], tools[key + "_sha256"]
        archive = CACHE / "tools" / url.rsplit("/", 1)[-1]
        download(url, archive, checksum)
        where = CACHE / "tools" / archive.name.removesuffix(".tar.xz").removesuffix(".tgz")
        if not where.exists():
            unpack(archive, where.with_name(where.name + ".tmp"))
            where.with_name(where.name + ".tmp").rename(where)
        made[key] = where
    env = {**os.environ, "PATH": str(made["node"] / "bin") + os.pathsep + os.environ["PATH"],
           "XDG_CACHE_HOME": str(CACHE / "tools" / "xdg"), "XDG_DATA_HOME": str(CACHE / "tools" / "xdg")}
    pnpm = [str(made["node"] / "bin" / "node"), str(made["pnpm"] / "bin" / "pnpm.cjs"), "--ignore-workspace"]
    say("  building the web page")
    with open(log, "a") as out:
        for step in (["install", "--frozen-lockfile", "--store-dir", str(CACHE / "pnpm-store")], ["run", "build"],
                     ["run", "build:header"]):
            if subprocess.run(pnpm + step, cwd=folder, env=env, stdout=out, stderr=subprocess.STDOUT).returncode:
                raise Problem(f"building the web page failed. The details are in {log}")
    if not (folder / "dist" / "gen_index_html.h").exists():
        raise Problem(f"building the web page made no gen_index_html.h. The details are in {log}")


def build_program(settings, program, cuda=False):
    """Compile a program that has no ready-made download. program: where its executable goes."""
    missing = system.missing_build_tools(cuda)
    if missing:
        raise Problem("to compile it, still missing: " + "; ".join(what for what, _ in missing)
                      + ". Run: workbench setup <music, image or video> --install")
    work = CACHE / "b"   # a short path: the compiler's own paths get very long
    shutil.rmtree(work, ignore_errors=True)
    for piece in settings["source"]:
        archive = CACHE / "programs" / piece["name"]
        download(piece["url"], archive, piece["sha256"])
        unpack(archive, work / "new")
        shutil.copytree(work / "new", work / "src" / piece["into"], dirs_exist_ok=True)
        shutil.rmtree(work / "new")
    say(f"  compiling {settings['name']}; this takes a few minutes")
    cmake, env = system.build_tools()
    options = list(settings["cmake"])
    if cuda:   # a CUDA build must use a compiler this CUDA supports
        options += system.cuda_host_flags()
        say("  using CUDA (set WORKBENCH_BACKEND=vulkan to use Vulkan instead)")
    log = work / "build.log"
    if "frontend" in settings:
        build_frontend(settings["frontend"], work / "src" / settings["frontend"]["into"], log)
    with open(log, "w") as out:
        for step in (["-S", str(work / "src"), "-B", str(work / "out"), *options],
                     ["--build", str(work / "out"), "--config", "Release", "--parallel", str(os.cpu_count())]):
            if subprocess.run([cmake, *step], env=env, stdout=out, stderr=subprocess.STDOUT).returncode:
                raise Problem(f"compiling {settings['name']} failed. The details are in {log}")
    made = next((work / "out").rglob(program.name), None)
    if not made:
        raise Problem(f"compiling finished but made no {program.name}. The details are in {log}")
    program.parent.mkdir(parents=True, exist_ok=True)
    for file in made.parent.iterdir():   # the programs and the libraries they load
        if file.is_file() and (file.name == program.name or ".so" in file.name or file.suffix == ".dll"):
            shutil.copy2(file, program.parent / file.name)
    if system.PLATFORM == "linux":   # there the libraries are spread over the build folder
        for file in (work / "out").rglob("*.so*"):
            shutil.copy2(file, program.parent / file.name)
    shutil.rmtree(work)
    say(f"  installed {settings['name']}")


def install(cat, name, own_model=False):
    """own_model: everything except the model file, for a start with the caller's own checkpoint."""
    wanted = catalog.files_needed(cat, name, own_model)
    missing = system.missing_requirements()
    if missing:
        raise Problem("missing: " + "; ".join(what for what, _ in missing) + ". Use 'Check setup' in the menu.")
    from . import packed, storage   # they import this module
    CACHE.mkdir(exist_ok=True)
    storage.apply(cat)
    need = catalog.to_download(cat, name, own_model)
    held = CACHE / "models"     # may be on another drive (storage.py)
    free = shutil.disk_usage(held if held.is_dir() else CACHE).free
    if need > free:
        raise Problem(f"not enough disk space: {need / 1e9:.1f} GB needed, {free / 1e9:.1f} GB free.")
    install_program(cat, catalog.model(cat, name)["kind"])
    for entry in wanted.values():
        packed.recall(cat, entry)   # does nothing unless it was compressed
        url = f"https://huggingface.co/{entry['repo']}/resolve/{entry['revision']}/{entry['path']}"
        download(url, catalog.cached(entry), entry["sha256"])
        link(catalog.cached(entry), catalog.installed_path(cat, entry))
    packed.touch(wanted.values())


KEPT = ("outputs", "data")   # inside each area; uninstall leaves these alone


def _is_only_copy_of_a_model(path, area):
    """A model file with no second copy anywhere, such as one you added or a program downloaded."""
    parts = path.relative_to(area).parts
    if parts[0] in KEPT or "venv" in parts or path.suffix.lower() not in (".safetensors", ".gguf", ".ckpt", ".pt", ".pth"):
        return False
    return path.is_file() and path.stat().st_nlink == 1 and path.stat().st_size > 1_000_000


def uninstall_plan(cat):
    """(things to delete, model files that exist nowhere else). What you made (outputs/) and the
    programs' settings (data/) are kept."""
    doomed, only_copy = [], []
    # Several kinds can share a folder (TextGen); each folder is listed once.
    for area in dict.fromkeys(catalog.area(cat, kind) for kind in cat["kinds"]):
        if area.exists():
            doomed += [p for p in area.iterdir() if p.name not in KEPT]
            only_copy += [f for f in area.rglob("*") if _is_only_copy_of_a_model(f, area)]
    if (catalog.ROOT / "Addons").exists():   # environments other programs asked for; they can add them again
        doomed.append(catalog.ROOT / "Addons")
    return doomed, only_copy


def uninstall(cat):
    doomed, only_copy = uninstall_plan(cat)
    moves = [(f, CACHE / "custom" / f.relative_to(catalog.ROOT)) for f in only_copy]   # keep the only copy
    for source, dest in moves:
        if dest.exists():
            raise Problem(f"{dest} already exists; move {source} somewhere safe first. Nothing was removed.")
    for source, dest in moves:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(source, dest)
    for p in doomed:   # rmtree removes a junction or link itself, not what it points to
        shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()    # moved to another drive: kept there
