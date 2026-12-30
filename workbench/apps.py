"""Programs with their own web page: their source, their Python environment, how to start them."""
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from . import install, ram, system
from .common import CACHE, PICTURES, ROOT, Problem, say

UV = CACHE / "uv" / ("uv" + system.EXE)
MODEL_FOLDERS = ("checkpoints", "loras", "vae", "text_encoders", "diffusion_models")


def get(cat, name):
    return cat["apps"][name]


def folder(cat, name):
    return ROOT / get(cat, name)["folder"] / name


def installed(cat, name):
    return (folder(cat, name) / ".installed").exists()


def models_for(cat, name):
    """The model files a program that takes one can be started with, smallest first."""
    found = [f for inside in get(cat, name).get("pick", []) for f in (ROOT / inside).rglob("*.gguf")
             if not f.name.startswith("mmproj")   # those only add picture reading to another model
             and not re.search(r"-(?!00001)\d{5}-of-\d{5}\.gguf$", f.name)]   # nor a later part of a split one
    return sorted(found, key=lambda f: (f.stat().st_size, f.name))


def pick_file(cat, name, wanted=None):
    """wanted: part of a file name. Without it, the smallest, which is the likeliest to fit."""
    found = models_for(cat, name)
    if not found:
        raise Problem("there is no text model yet. Run: workbench install vision, or put a .gguf file in TextGen/models.")
    if not wanted:
        return found[0]
    matching = [f for f in found if f.name == wanted] or [f for f in found if wanted.lower() in f.name.lower()]
    if len(matching) != 1:
        raise Problem(f"'{wanted}' matches {len(matching)} models. There are: {', '.join(f.name for f in found)}")
    return matching[0]


def graphics():
    """Which PyTorch build this computer needs: 'cu130', 'cu126' (older cards or drivers) or 'cpu'."""
    if not shutil.which("nvidia-smi"):
        return "cpu"
    done = subprocess.run(["nvidia-smi", "--query-gpu=compute_cap,driver_version", "--format=csv,noheader"],
                          capture_output=True, text=True)
    rows = [line.split(",") for line in done.stdout.splitlines() if "," in line]
    if done.returncode or not rows:
        return "cpu"
    # CUDA 13 dropped cards before Turing (7.5) and needs driver 580 or newer.
    new = all(float(cap) >= 7.5 and int(driver.strip().split(".")[0]) >= 580 for cap, driver in rows)
    return "cu130" if new else "cu126"


def python_in(venv):
    return venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def _uv(*args):
    if subprocess.run([str(UV), *args], stdout=sys.stderr, cwd=ROOT).returncode:
        raise Problem("setting up Python packages failed (see above). Run the same command again.")


def install_app(cat, name):
    app = get(cat, name)
    top = folder(cat, name)
    source, venv = top / "app", top / "venv"
    (top / ".installed").unlink(missing_ok=True)
    if "download" in app:   # a ready-made program
        pin = app["download"][system.PLATFORM]
        archive = CACHE / "programs" / pin["url"].rsplit("/", 1)[-1]
        install.download(pin["url"], archive, pin["sha256"])
        program = top / (app["executable"] + system.EXE)
        install.link(archive, program)
        program.chmod(0o755)   # no effect on Windows
        (top / ".installed").write_text("")
        return
    source.mkdir(parents=True, exist_ok=True)
    for piece in app.get("source", []):
        target = source / piece["into"]
        archive = CACHE / "programs" / f"{name}-{piece['url'].rsplit('/', 1)[-1]}"
        install.download(piece["url"], archive, piece["sha256"])
        unpacked = top / "unpacking"
        shutil.rmtree(unpacked, ignore_errors=True)
        install.unpack(archive, unpacked)
        shutil.copytree(unpacked, target, dirs_exist_ok=True)
        shutil.rmtree(unpacked)
    variant = graphics()
    if variant != "cpu":
        variant = app.get("torch", variant)
    say(f"  setting up Python for {app['title']} ({variant}); the first time downloads several GB")
    if not python_in(venv).exists():
        _uv("venv", str(venv), "--python", app["python"], "--managed-python", "--seed")
    lock = ROOT / "locks" / f"{name}-{system.PLATFORM}-{variant}.txt"
    if lock.exists():
        wanted = ["-r", str(lock)]
    elif "requirements" not in app:
        wanted = app["also"]
    else:
        say(f"  no tested package list for {system.PLATFORM}/{variant} yet; choosing versions now")
        listed = (source / app["requirements"]).read_text(encoding="utf-8").splitlines()
        skip = re.compile(rf"^({'|'.join(app.get('skip', [])) or '(?!)'})([=<>~# ]|$)")
        chosen = top / "requirements.txt"
        chosen.write_text("\n".join([x for x in listed if not skip.match(x)] + app["also"]), encoding="utf-8")
        wanted = ["-r", str(chosen)]
    override = []
    if "override" in app:   # versions insisted on although a library asks for others
        (top / "override.txt").write_text("\n".join(app["override"]), encoding="utf-8")
        override = ["--override", (top / "override.txt").relative_to(ROOT).as_posix()]
    # A relative path: uv splits this option's value at spaces.
    _uv("pip", "install", "--python", str(python_in(venv)), "--torch-backend", variant,
        "--build-constraint", "locks/build-constraint.txt", *override, *wanted)
    models = ROOT / app["folder"] / "models"
    for kind in MODEL_FOLDERS:
        (models / kind).mkdir(parents=True, exist_ok=True)
    lines = "".join(f"    {kind}: {kind}\n" for kind in MODEL_FOLDERS)
    (top / "models.yaml").write_text(f"workbench:\n    base_path: '{models.as_posix()}'\n{lines}", encoding="utf-8")
    (top / ".installed").write_text("")


def _fill_in_settings(path, wanted):
    """Add settings that are missing or empty to a program's JSON settings file."""
    current = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    added = {key: value for key, value in wanted.items() if not current.get(key)}
    if added:
        path.write_text(json.dumps({**current, **added}, indent=4), encoding="utf-8")


def share_models(cat, name, url):
    """Tell a running InvokeAI about model files it does not know yet. Returns how many."""
    app = get(cat, name)
    folders = app.get("share_models", [])
    if not folders:
        return 0
    with urllib.request.urlopen(url + "/api/v2/models/", timeout=30) as reply:
        known = {Path(m["path"]).name for m in json.load(reply)["models"]}
    added = 0
    for inside in folders:
        for file in sorted((ROOT / app["folder"] / "models" / inside).glob("*.safetensors")):
            if file.name in known:
                continue
            query = urllib.parse.urlencode({"source": str(file), "inplace": "true"})
            request = urllib.request.Request(f"{url}/api/v2/models/install?{query}", b"{}",
                                             {"Content-Type": "application/json"})
            urllib.request.urlopen(request, timeout=30).close()
            added += 1
    return added


def command(cat, name, host, port, cpu, model=None):
    """(command line, extra environment, working folder)"""
    app = get(cat, name)
    top = folder(cat, name)
    outputs = PICTURES
    for folder_name in app.get("output_folders", []):
        (outputs / folder_name).mkdir(parents=True, exist_ok=True)
    # Its settings and databases, kept apart from what you make.
    data = ROOT / app["folder"] / "data" / name
    data.mkdir(parents=True, exist_ok=True)
    # What it downloads while in use stays in the cache, so it survives uninstall.
    kept = CACHE / "ondemand" / name
    kept.mkdir(parents=True, exist_ok=True)
    for inside in app.get("kept_folders", []):
        (kept / inside).mkdir(exist_ok=True)
    for inside in app.get("links", []):
        link = top / "app" / inside
        if not link.exists():
            (kept / inside).mkdir(exist_ok=True)
            system.link_folder(link, kept / inside)
    values = {"port": port, "host": host, "app": (top / "app").as_posix(), "outputs": outputs.as_posix(), "data": data.as_posix(),
              "kept": kept.as_posix(), "models": (ROOT / app["folder"] / "models").as_posix(),
              "listen": "" if host == "127.0.0.1" else "--listen"}
    def fill(text):   # not str.format: settings files contain braces of their own
        for key, value in values.items():
            text = text.replace("{" + key + "}", str(value))
        return text

    if "settings" in app:
        _fill_in_settings(data / "config.json", {key: fill(value) for key, value in app["settings"].items()})
    for file_name, content in app.get("write", {}).items():
        (top / "app" / file_name).write_text(fill(content), encoding="utf-8")
    if "download" in app:   # it uses any card through Vulkan, not only NVIDIA's
        on_cpu = cpu or not system.graphics_cards()
        program, working = [str(top / (app["executable"] + system.EXE))], top
        values["model"] = model
        # A model that reads pictures needs its companion file, which sits beside it.
        for extra in sorted(model.parent.glob("mmproj-*.gguf")):
            if model.name.startswith(extra.stem.removeprefix("mmproj-").rsplit("-", 1)[0] + "-"):
                values["mmproj"] = extra
    else:
        on_cpu = cpu or graphics() == "cpu"
        python = python_in(top / "venv")
        program, working = [str(python)], top / "app"
        if "executable" in app:
            program = [str(python.with_name(app["executable"] + system.EXE))]
    # Split first, then fill in: the paths may contain spaces.
    words = [fill(word) for word in app["start"].split()]
    cmd = program + [word for word in words if word]
    cmd += app.get("cpu" if on_cpu else "gpu", "").split()
    if "mmproj" in values:
        cmd += ["--mmproj", str(values["mmproj"])]
    env = {"HF_HOME": str(kept / "huggingface"), "TORCH_HOME": str(kept / "torch"),
           "HF_HUB_DISABLE_TELEMETRY": "1", "GRADIO_ANALYTICS_ENABLED": "False", "PYTHONUNBUFFERED": "1", "CUDA_DEVICE_ORDER": "PCI_BUS_ID"}
    env.update({key: fill(value) for key, value in app.get("env", {}).items()})
    if on_cpu:
        env.update(app.get("cpu_env", {}))
    if "ram_env" in app and ram.chosen() not in (ram.UNSET, None):
        env[app["ram_env"]] = str(ram.chosen())
    card = _largest_nvidia()
    if card is not None and "CUDA_VISIBLE_DEVICES" not in os.environ:
        env["CUDA_VISIBLE_DEVICES"] = card
    return cmd, env, working


def _largest_nvidia():
    if not shutil.which("nvidia-smi"):
        return None
    done = subprocess.run(["nvidia-smi", "--query-gpu=index,memory.total", "--format=csv,noheader,nounits"],
                          capture_output=True, text=True)
    rows = [line.split(",") for line in done.stdout.splitlines() if "," in line]
    return max(rows, key=lambda r: int(r[1]))[0].strip() if done.returncode == 0 and rows else None
