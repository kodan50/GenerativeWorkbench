"""How a server is started. What files and options a model needs is in the catalog."""
import json
import re
import subprocess
from pathlib import Path

from . import ram, system
from .common import ROOT, Problem, words


def command(program, kind, model, files, host, port, cpu, more=(), cards=None):
    """program: path of the executable. files: {option name: path}. more: arguments added as given.
    cards: which graphics cards it may use, as positions in system.graphics_cards() (None: the largest, or
    every one for a text model when that is chosen). Another server may be using the others."""
    if program.stem == "ace-server":   # given the folder of models, not each file
        folder = next(iter(files.values())).parent
        device = "CPU" if cpu else _best_device(program, ["--models", str(folder), "--device", "list"], cards)
        return [str(program), "--host", host, "--port", str(port), "--models", str(folder), *words(kind["options"]),
                "--device", device]
    listen = "--listen-ip" if program.stem == "sd-server" else "--host"
    listen_port = "--listen-port" if program.stem == "sd-server" else "--port"
    cmd = [str(program), listen, host, listen_port, str(port)]
    for option, path in files.items():
        if "+" in option:   # a later part of a split file; the program finds it by its name
            continue
        cmd += [f"--{option}", str(path)]
    cmd += [*words(kind["options"]), *words(model["options"]), *more]
    if program.stem == "sd-server":
        cmd += ["--backend", "cpu" if cpu else _best_device(program, cards=cards).lower()]
    else:
        split = kind["name"] == "text" and (ram.all_cards() if cards is None else len(cards) > 1)
        cmd += ["--device", "none" if cpu else (_every_device if split else _best_device)(program, cards=cards)]
    if "system_prompt" in model:   # standing instructions, as the default on the program's chat page
        prompt = (ROOT / "catalogs" / "prompts" / f"{model['system_prompt']}.txt").read_text(encoding="utf-8")
        cmd += ["--ui-config", json.dumps({"systemMessage": prompt.strip()})]
    return cmd


def _device_of(card, all_cards, listed):
    """The program's name for one card. Cards with the same name are matched in the order they are listed."""
    name = all_cards[card][0]
    same = sum(1 for other, _ in all_cards[:card] if other == name)
    found = [device for device, described in listed if name in described]
    return found[same] if same < len(found) else None


def _best_device(program, ask=("--list-devices",), cards=None):
    """The program's name (Vulkan0, ...) for the largest of the cards it may use (given as positions; None: all).
    Left to itself it may pick a smaller card, or spread the model onto built-in graphics."""
    every = system.graphics_cards()
    if not every:
        raise Problem("no graphics card found. Use --cpu (slow).")
    card = max(range(len(every)) if cards is None else cards, key=lambda i: every[i][1])
    device = _device_of(card, every, _devices(program, ask))
    if not device:
        raise Problem(f"the program cannot use {every[card][0]}. Update the graphics driver, or use --cpu (slow).")
    return device


def _every_device(program, ask=("--list-devices",), cards=None):
    """The names of the cards it may use (default: all), comma-separated; llama.cpp then splits the model's
    layers across them. Built-in graphics is left out."""
    every = system.graphics_cards()
    use = list(range(len(every))) if cards is None else list(cards)
    if len(use) < 2:
        return _best_device(program, ask, cards)
    listed = _devices(program, ask)
    found = [d for d in (_device_of(i, every, listed) for i in use) if d]
    if len(found) < len(use):
        raise Problem(f"the program can use only {len(found)} of your {len(use)} cards. "
                      "Use one card: workbench cards one")
    order = [device for device, _ in listed]
    return ",".join(sorted(found, key=order.index))


def _devices(program, ask=("--list-devices",)):
    """[(the program's name for a card, its description)]"""
    done = subprocess.run([str(program), *ask], capture_output=True, text=True,
                          env=system.program_env(Path(program).parent))
    listed = re.findall(r"^\s*((?:Vulkan|CUDA)\d+)[:\s]+(.+)$", done.stdout, re.M)
    # Some programs list the cards only in Vulkan's own start-up lines: "ggml_vulkan: 0 = name (...)".
    return listed or [(f"Vulkan{number}", described)
                      for number, described in re.findall(r"^ggml_vulkan: (\d+) = (.+)$", done.stderr, re.M)]
