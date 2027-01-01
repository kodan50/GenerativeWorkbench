"""Share a trigger-word scan between graphics cards: `workbench triggers ... --on NAME,NAME`.

Each Muster machine named is claimed, given this workbench's code and the scan's model files (copied from
here, so nothing is downloaded that this computer already has), has the add-on set up, and then runs one
worker per graphics card (ModelScanner/triggerscan/worker.py). "this" means this computer's card.
"all" means every other computer that is on and that nobody else holds.
"""
import contextlib
import json
import sys

from . import addons, cluster, remote, sync
from .common import ROOT, Problem, say

TOOL = ROOT / "ModelScanner" / "triggerscan"
DESCRIPTION = "ModelScanner/triggerscan/addon.toml"
PYTHON = "Addons/triggerscan/venv/bin/python"
WORKER = "ModelScanner/triggerscan/worker.py"
TTL = 4 * 3600


def needs_sdxl(paths):
    sys.path.append(str(ROOT / "ModelScanner"))
    import modeltype
    for path in paths:
        for file in sorted(path.rglob("*.safetensors")) if path.is_dir() else [path]:
            try:
                with open(file, "rb") as f:
                    header = json.loads(f.read(int.from_bytes(f.read(8), "little")))
                tensors = {k: v for k, v in header.items() if k != "__metadata__"}
                described = modeltype.classify(tensors, header.get("__metadata__") or {})[0]
            except Exception:   # a broken file is the scan's to report
                continue
            if described.endswith("for SDXL") or any(k.startswith("lora_te2_") for k in tensors):
                return True
    return False


def names_for(wanted):
    """The computers meant by --on."""
    names = list(dict.fromkeys(n.strip() for n in wanted.split(",") if n.strip()))
    if "all" not in names:
        return names
    found, problem = cluster.machines()
    if problem:
        say(problem)
    others = [m["node"] for m in found if not m["local"] and m["online"] and not m.get("claimed_by")]
    return [n for n in names if n != "all"] + [n for n in others if n not in names]


def card_names(found):
    """The cards worth a worker: the ones that could run a model, not built-in graphics or video chips."""
    return [c for c in found if cluster._can_compute(c)]


def send_files(where, files):
    """Put the scan's model files in the machine's download cache, so that setting up there fetches none of them."""
    for entry in files:
        local = addons.folder("triggerscan") / "files" / entry["to"]
        if local.is_file():
            sync.send(where, local, f"{remote.folder(where)}/cache/models/{entry['sha256']}", local.name,
                      entry["sha256"], remote.ssh, sync.stream)


def set_up(name, files, groups):
    """Workers for one computer's cards: [{name, command}]."""
    where = remote.target(name)
    remote.allow_card(where)
    remote.deploy(where)
    send_files(where, files)
    say(f"  {name}: setting up the scan ...")
    remote.run_there(where, ["addon", "add", DESCRIPTION, "--yes", *[x for g in groups for x in ("--with", g)]])
    code, out = remote.ssh(where, f"cd {remote.folder(where)} && {PYTHON} {WORKER} --cards")
    if code:
        raise Problem(f"{name} could not list its graphics cards.")
    cards = card_names(json.loads(out.strip().splitlines()[-1])["cards"])
    if not cards:
        raise Problem(f"{name} has no graphics card that can do this.")
    return [{"name": name, "command": [*remote.SSH, where,
                                       f"cd {remote.folder(where)} && VK_DEVICE_NAME={sync.quote(card)} {PYTHON} -u {WORKER}"]}
            for card in cards]


@contextlib.contextmanager
def workers(wanted, paths, python):
    """The worker list for TRIGGERSCAN_WORKERS. The claims taken are released on the way out."""
    names = names_for(wanted)
    groups = ["sdxl"] if needs_sdxl(paths) else []
    addons.add(str(TOOL / "addon.toml"), groups)   # this computer's copy is what gets sent
    addons.recall("triggerscan")
    plan = addons.read(str(TOOL / "addon.toml"))
    _, files = addons._selected(plan, groups)
    claimed, specs = [], []
    try:
        for name in names:
            if name == "this":
                specs.append({"name": "this computer", "command": [str(python), "-u", str(TOOL / "worker.py")]})
                continue
            try:
                if name not in remote.sessions():   # an open `workbench remote` session holds its claim and keeps it
                    cluster.call("wake", name, timeout=600)
                    claim = cluster.call("claim", name, "-j", "workbench-triggers", "-t", str(TTL), allow_failure=True)
                    if not claim.get("ok"):
                        holder = (claim.get("holder") or {}).get("owner", "someone else")
                        raise Problem(f"{name} is claimed by {holder}.")
                    claimed.append(name)
                specs += set_up(name, files, groups)
            except Problem as problem:
                say(f"{name} was left out: {problem}")
        if not specs:
            raise Problem("none of those computers can scan right now.")
        yield specs
    finally:
        for name in claimed:
            released = cluster.call("release", name, allow_failure=True)
            if not released.get("ok"):
                say(f"The claim on {name} was not released: {released}")
