"""What triggerscan asks of the workbench: model files, and its image server."""
import base64
import io
import json
import os
import subprocess
import sys
import urllib.request

from PIL import Image

import lib

COMMAND = str(lib.WORKBENCH / ("workbench.cmd" if os.name == "nt" else "workbench.sh"))
DESCRIPTION = str(lib.ROOT / "addon.toml")


def run(*args):
    """A workbench command with --json: its answer. Progress messages go straight to the screen."""
    done = subprocess.run([COMMAND, *args, "--json"], stdout=subprocess.PIPE, text=True, errors="replace")
    text = done.stdout[done.stdout.find("{"):]
    try:
        answer = json.loads(text)
    except ValueError:
        raise SystemExit(f"workbench {args[0]} failed:\n{done.stdout.strip()[-800:]}")
    if done.returncode or answer.get("ok") is False:
        raise SystemExit(f"workbench {args[0]} failed: {answer.get('error') or answer}")
    return answer


def confirm(question):
    """Stop unless downloading was agreed to: --yes, or a yes at the keyboard."""
    if os.environ.get("TRIGGERSCAN_YES"):
        return
    if not sys.stdin.isatty():
        raise SystemExit(f"{question} Run again with --yes.")
    print(f"{question} [y/N] ", end="", flush=True)
    if input().strip().lower() != "y":
        raise SystemExit("Nothing was downloaded.")


def ensure(*groups):
    """Have these groups of addon.toml's model files, asking before anything is downloaded."""
    flags = [x for g in groups for x in ("--with", g)]
    plan = run("addon", "add", DESCRIPTION, *flags)
    if plan["current"]:
        return
    print(f"\nThe workbench will download {plan['download_bytes'] / 1e9:.1f} GB of model files from huggingface.co"
          f" ({', '.join(groups) or 'base'}):")
    for f in plan["files"]:
        if f["group"] in groups or not groups:
            print(f"  {f['bytes'] / 1e9:6.2f} GB  {f['to']}  ({f['repo']})")
    if plan["download_bytes"]:
        confirm("Download them?")
    run("addon", "add", DESCRIPTION, *flags, "--yes")


class ImageServer:
    """The workbench's SD 1.5 image server with our checkpoint and LoRA folder; stopped again if we started it."""

    def __init__(self, checkpoint, lora_dir):
        if not list((lib.WORKBENCH / "ImageGen" / "stable-diffusion.cpp").glob("sd-server*")):
            confirm("The pictures need the workbench's image program. Download and install it?")
            run("install", "sd15", "--own-model")
        self.args = ("start", "sd15", "--model-file", str(checkpoint), "--lora-dir", str(lora_dir))

    def __enter__(self):
        # Never share or stop a server somebody else started. With none running, "stop image" means ours.
        if any(s["kind"] == "image" for s in run("status")["running"]):
            raise SystemExit("An image server is already running. Stop it first: workbench stop image")
        self.url = run(*self.args)["url"].rstrip("/")
        return self

    def __exit__(self, *_):
        run("stop", "image", "--here")   # a failure to stop is reported, not hidden

    def draw(self, prompt, negative, seed, count, lora=None, strength=0.8):
        """count pictures with seeds seed, seed+1, ... . The LoRA goes in its own field: sd-server
        reads a <lora:...> tag in the prompt as ordinary text."""
        body = {"prompt": prompt, "negative_prompt": negative, "seed": seed, "batch_size": count,
                "steps": 20, "cfg_scale": 7.0, "width": 512, "height": 512, "sampler_name": "dpm++2m", "clip_skip": 2}
        if lora:
            body["lora"] = [{"path": lora, "multiplier": strength}]
        request = urllib.request.Request(self.url + "/sdapi/v1/txt2img", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=900) as response:
            pictures = json.load(response)["images"]
        return [Image.open(io.BytesIO(base64.b64decode(p))).convert("RGB") for p in pictures]


class RemoteImageServer(ImageServer):
    """The same on another computer (workbench/triggerpaint.py); draw() is used unchanged."""

    def __init__(self, node, checkpoint, lora_dir):
        self.node, self.args = node, (checkpoint, lora_dir)

    def __enter__(self):
        sys.path.append(str(lib.WORKBENCH))
        from workbench import triggerpaint
        self.context = triggerpaint.server(self.node, *self.args)
        self.url = self.context.__enter__()
        return self

    def __exit__(self, *problem):
        return self.context.__exit__(*problem)
