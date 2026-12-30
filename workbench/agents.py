"""Coding agents: programs in a terminal window that read, edit and run things in a folder you choose,
using a text model on this computer."""
import json
import os
import subprocess
import sys
from pathlib import Path

from . import catalog, install, servers, system
from .common import CACHE, ROOT, Problem, say

GROUPS = ("General", "Programming")   # the text models worth giving an agent


def get(cat, name):
    return cat["agents"][name]


def folder(cat, name):
    return ROOT / get(cat, name)["folder"] / name


def data(cat, name):
    """Its settings and past sessions. Uninstall keeps this."""
    return ROOT / get(cat, name)["folder"] / "data" / name


def installed(cat, name):
    return (folder(cat, name) / ".installed").exists()


def install_agent(cat, name):
    agent = get(cat, name)
    pin = agent["download"][system.PLATFORM]
    # The file name carries no version, so the checksum keeps an old download from being taken for this one.
    archive = CACHE / "programs" / f"{pin['sha256'][:8]}-{pin['url'].rsplit('/', 1)[-1]}"
    install.download(pin["url"], archive, pin["sha256"])
    top = folder(cat, name)
    (top / ".installed").unlink(missing_ok=True)
    install.unpack(archive, top)
    (top / (agent["executable"] + system.EXE)).chmod(0o755)   # no effect on Windows
    (top / ".installed").write_text("")


def models(cat):
    """Installed models an agent can use, the recommended one first."""
    have = [n for n in catalog.of_kind(cat, "text")
            if cat["models"][n].get("group") in GROUPS and catalog.installed(cat, n)]
    if not have:
        return []
    hw = catalog.hardware()
    fit = catalog.fits(cat, hw["gpu_mb"], hw["ram_mb"], hw["text_gpu_mb"])
    return sorted(have, key=lambda n: (fit[n] != "recommended", fit[n] == "too big", -cat["models"][n]["rank"]))


def recent(cat, name):
    """Folders it was opened in, latest first."""
    try:
        listed = json.loads((data(cat, name) / "recent.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [p for p in listed if Path(p).is_dir()]


def _remember(cat, name, where):
    listed = [str(where)] + [p for p in recent(cat, name) if p != str(where)]
    (data(cat, name) / "recent.json").write_text(json.dumps(listed[:5], indent=2), encoding="utf-8")


def _settings(cat, name, server):
    """(file, environment): everything it keeps stays in the project, and it talks to our model only."""
    home = data(cat, name)
    home.mkdir(parents=True, exist_ok=True)
    context = server["context"]
    config = home / "config.json"
    config.write_text(json.dumps({
        "$schema": "https://opencode.ai/config.json",
        "model": "workbench/local",
        "small_model": "workbench/local",
        "enabled_providers": ["workbench"],
        "providers": {"workbench": {
            "name": "Workbench (this computer)",
            "package": "@opencode/ai/providers/openai-compatible",
            "settings": {"baseURL": server["url"] + "/v1"},
            "models": {"local": {"name": server["model"], "capabilities": {"tools": True, "input": ["text"], "output": ["text"]},
                                 "limit": {"context": context, "output": context // 4}}}}},
        "permissions": [{"action": action, "resource": "*", "effect": "ask"}
                        for action in ("edit", "shell", "external_directory")],
        "websearch": False,
        "share": "disabled",
        "update": "disable",
    }, indent=2), encoding="utf-8")
    env = dict(os.environ)
    for mine in ("PYTHONPATH", "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR"):   # not for the commands it runs
        env.pop(mine, None)
    env.update({f"XDG_{kind.upper()}_HOME": str(home / kind) for kind in ("config", "data", "cache", "state")})
    env.update({"OPENCODE_CONFIG": str(config), "OPENCODE_DISABLE_FREE_MODELS": "1", "OPENCODE_DISABLE_MODELS_FETCH": "1",
                "OPENCODE_DISABLE_AUTOUPDATE": "1", "OPENCODE_DISABLE_CLAUDE_CODE": "1"})
    return config, env


def open_in(cat, name, where, model=None, context=None, session=None, owner=None):
    """Start the model if needed, then the agent in the folder 'where'. Returns the model's server.
    context: tokens of working memory, instead of the agent's usual amount."""
    agent = get(cat, name)
    if not installed(cat, name):
        raise Problem(f"{agent['title']} is not installed. Run: workbench install {name}")
    where = Path(where).expanduser().resolve()
    if not where.is_dir():
        raise Problem(f"there is no folder {where}")
    have = models(cat)
    model = model or (have[0] if have else None)
    if model not in have:
        raise Problem("it needs a text model. Run: workbench install text" if not have else
                      f"an agent can use: {', '.join(have)}")
    server, _ = servers.start(cat, model, context=context or agent["session_context" if session else "context"], session=session, owner=owner)
    _, env = _settings(cat, name, server)
    _remember(cat, name, where)
    command = [str(folder(cat, name) / (agent["executable"] + system.EXE)), "--standalone"]
    if sys.platform == "win32":   # its own window
        subprocess.Popen(command, cwd=where, env=env, creationflags=subprocess.CREATE_NEW_CONSOLE)
    else:
        say("Opening it here. Leave it to come back.")
        subprocess.run(command, cwd=where, env=env)
    return server
