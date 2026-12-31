"""`workbench triggers`: which words does a LoRA react to?

The work is done by ModelScanner/triggerscan, which is set up as an add-on the first time (addon.toml there
says what it needs). Nothing is downloaded without --yes or a yes at the keyboard.
"""
import contextlib
import json
import os
import subprocess
import sys
from pathlib import Path

from . import addons, triggerfarm
from .common import ROOT, Problem

TOOL = ROOT / "ModelScanner" / "triggerscan"


def interactive():
    return sys.stdin is not None and sys.stdin.isatty()


def run(paths, images=False, model=None, strength=0.8, top=20, redo=False, yes=False, as_json=False,
        phrases=False, ask=None, on=None):
    """(data, text). data["done"] is False when setting up still needs a yes."""
    if model and not images:
        raise Problem("--model only matters together with --images")
    if ask and not phrases:
        raise Problem("--ask only matters together with --phrases")
    description = str(TOOL / "addon.toml")
    plan = addons.plan(description)
    if not plan["current"]:
        if not yes:
            need = (f"Setting up downloads Python packages from {addons.INDEX} and "
                    f"{plan['download_bytes'] / 1e9:.1f} GB of model files from huggingface.co "
                    "(listed by: workbench addon add ModelScanner/triggerscan/addon.toml).")
            if as_json or not interactive():
                return {"done": False, "needs": plan}, f"{need}\nRun again with --yes to do it."
            if input(f"{need}\nDownload and install? [y/N] ").strip().lower() != "y":
                return {"done": False, "needs": plan}, "Nothing was installed."
        addons.add(description)
    python = addons.python_of("triggerscan")   # unpacks its model files if they were compressed
    command = [str(python), str(TOOL / "find_triggers.py"), *map(str, paths),
               "--strength", str(strength), "--top", str(top)]
    command += ["--images"] * images + (["--model", model] if model else []) + ["--redo"] * redo
    command += ["--json"] * as_json
    command += ["--phrases"] * phrases + (["--ask", ask] if ask else [])
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    if yes:
        env["TRIGGERSCAN_YES"] = "1"
    farm = triggerfarm.workers(on, [Path(p) for p in paths], python) if on else contextlib.nullcontext()
    with farm as workers:
        if workers:
            env["TRIGGERSCAN_WORKERS"] = json.dumps(workers)
            others = list(dict.fromkeys(w["name"] for w in workers if w["name"] != "this computer"))
            env["TRIGGERSCAN_PAINTERS"] = json.dumps(others if images else [])
        done = subprocess.run(command, env=env, stdout=subprocess.PIPE if as_json else None,
                              encoding="utf-8", errors="replace")
    answer = {}
    if as_json:
        try:
            answer = json.loads(done.stdout)
        except ValueError:
            pass
    if done.returncode or "error" in answer:
        raise Problem(answer.get("error") or "the scan did not finish; see the messages above")
    return {"done": True, **answer}, ""   # without --json the tool has already printed its report
