"""The other computers' alerts, brought here, and their dropped cards told to Muster.

Each computer keeps its own record (health.py). While a session is open its keep-alive asks for it (collect). A card that
computer has marked is flagged in Muster for that kind of job, so every Muster tool leaves it alone. The flag is the
workbench's own ("by workbench"): it is cleared again when that computer has restarted. Flags set by a person are never
touched."""
import json
import subprocess

from . import cluster, health, remote
from .common import CACHE, Problem

FILE = CACHE / "fleet-health.json"
MISSES = 3           # this many looks in a row without reaching the computer before it is reported
BY = "workbench"
REASON = "card-dropped-twice-reboot"      # one plain word: the Windows shim passes nothing else on
ASKING = (Problem, subprocess.TimeoutExpired, OSError)


def load():
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(data):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    temp = FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temp.replace(FILE)


def alerts():
    return [{**a, "node": node} for node, there in load().items() for a in there.get("alerts", [])]


def _reachable(where):
    try:
        return remote.ssh(where, "true", timeout=20)[0] == 0
    except ASKING:
        return False


def gpu_number(node, card_name, position):
    """The card's number in Muster's profile (what `muster flag --gpu` takes), or None if it cannot be told."""
    gpus = cluster.call("profile", node, timeout=120)["nodes"][0].get("gpus", [])
    usable = [(i, g["name"]) for i, g in enumerate(gpus)
              if (g.get("mem_mb") or 0) >= cluster.MIN_CARD_MB and cluster._can_compute(g["name"])]
    if len(usable) == 1:
        return usable[0][0]
    low = (card_name or "").lower()
    same = [i for i, name in usable if low and (low in name.lower() or name.lower() in low)]
    if len(same) == 1:
        return same[0]
    return usable[position][0] if position is not None and 0 <= position < len(usable) else None


def _flag(node, alert, flags):
    key = f"{alert['kind']}:{alert['card']}"
    if key in flags:
        return
    try:
        gpu = gpu_number(node, alert["card_name"], alert["card"])
        answer = cluster.call("flag", node, *([] if gpu is None else ["--gpu", str(gpu)]), "--for", alert["kind"],
                              "--by", BY, "--reason", REASON, allow_failure=True)
    except (Problem, LookupError):
        answer = {}
    if answer.get("ok"):
        flags[key] = {"id": answer["id"], "boot": alert["boot"]}
    else:                    # Muster keeps flags on the machine itself, so it must be reachable: try again at the next look
        alert["message"] += " (The Muster flag is not saved yet; it will be tried again.)"


def collect(node, where, watching=True):
    """Ask one computer for its alerts, and flag what it has marked. Returns its alerts.
    watching: this is one of the keep-alive's regular looks, so not getting an answer counts."""
    data = load()
    there = data.get(node) or {"alerts": [], "flags": {}, "misses": 0}
    try:
        answer = remote.run_there(where, ["health"], timeout=30)
        if not isinstance(answer, dict):
            raise Problem("no answer")
    except ASKING:
        if not watching:
            return there["alerts"]
        if _reachable(where):        # it answers, but its workbench could not say (an older copy): nothing to report
            there["misses"] = 0
        else:
            there["misses"] += 1
            if there["misses"] >= MISSES and not any(a["type"] == "unreachable" for a in there["alerts"]):
                there["alerts"].append({"type": "unreachable", "needs_reboot": True, "message":
                                        f"{node} stopped answering while in use. It may be frozen (a graphics card can do that) "
                                        "or off the network; it may need a reboot."})
    else:
        there["misses"], there["alerts"] = 0, answer.get("alerts", [])
        for alert in there["alerts"]:
            if alert.get("needs_reboot"):
                _flag(node, alert, there["flags"])
    if there["alerts"] or there["flags"] or there["misses"] or node in data:       # nothing to remember about a healthy one
        data[node] = there
        _save(data)
    return there["alerts"]


def review(online):
    """Before choosing computers: for each online one with something on record, see whether it has restarted (then our flags
    come off), or whether the user took our flag off (then that computer forgets its mark too)."""
    for node, there in list(load().items()):
        if node not in online or not (there.get("alerts") or there.get("flags")):
            continue
        try:
            where = remote.target(node)
            boot = remote.run_there(where, ["health"], timeout=30)["boot"]
            flags = there.get("flags", {})
            kept = {f["id"] for f in cluster.call("flags", node, timeout=120).get("flags", [])} if flags else set()
            for key, flag in list(flags.items()):
                if not health.same_boot(flag["boot"], boot):
                    if flag["id"] in kept:
                        cluster.call("unflag", node, flag["id"], "--by", BY, allow_failure=True)
                elif flag["id"] not in kept:
                    remote.run_there(where, ["health", "--clear"], timeout=30)
                else:
                    continue
                data = load()
                data[node]["flags"].pop(key, None)
                _save(data)
            collect(node, where)
        except ASKING:
            pass
