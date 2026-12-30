"""This computer's record of servers that lost their graphics card or crashed.

The watcher beside each server (watch.py) writes it. A card that drops twice within an hour is marked: it is not used for
that kind of job until the computer restarts (or `workbench health --clear`). Anything that wants to tell the user reads
alerts(). Records from before the last restart are forgotten, since a restart is what brings a dropped card back."""
import json
import re
import time

from . import system
from .common import CACHE

FILE = CACHE / "health.json"
REPEAT_S = 3600      # a second loss within this long marks the card; one alone is often a driver reset that recovers
# what the model servers print when the card is gone (Vulkan, CUDA). Running out of memory is NOT one of these.
LOST = re.compile(rb"device[ _-]?lost|DeviceLostError|fallen off the bus|unspecified launch failure", re.I)


def same_boot(a, b):
    return abs(a - b) < 180      # the boot time is worked out from the clock, so it wobbles a little


def _read():
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    boot = system.boot_time()
    return {"incidents": [i for i in data.get("incidents", []) if same_boot(i["boot"], boot)], "stopped": data.get("stopped", [])}


def _write(data):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    temp = FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temp.replace(FILE)


def expect_stop(pid, started_at):
    """The workbench is about to stop this server itself, so its ending is not a crash."""
    data = _read()
    data["stopped"] = [*data["stopped"], [pid, started_at]][-20:]
    _write(data)


def was_expected(pid, started_at):
    return [pid, started_at] in _read()["stopped"]


def record(what, server, detail=""):
    """what: "card_lost" or "crashed". server: {"kind", "model", "card" (position or None), "card_name"}."""
    data, now = _read(), time.time()
    kind = "text" if server.get("kind") == "reason" else server.get("kind")
    incident = {"id": f"{int(now * 1000)}", "at": int(now), "boot": system.boot_time(), "type": what, "kind": kind,
                "model": server.get("model"), "card": server.get("card"), "card_name": server.get("card_name"), "detail": detail[:300]}
    incident["marked"] = what == "card_lost" and incident["card"] is not None and any(
        i["type"] == "card_lost" and (i["card"], i["card_name"]) == (incident["card"], incident["card_name"])
        and now - i["at"] <= REPEAT_S for i in data["incidents"])
    data["incidents"] = [*data["incidents"], incident][-50:]
    _write(data)
    return incident


def marked():
    """{(card position, card name): {kinds of job it is no longer used for}}."""
    incidents = _read()["incidents"]
    bad = {(i["card"], i["card_name"]) for i in incidents if i.get("marked")}
    return {card: {i["kind"] for i in incidents if i["type"] == "card_lost" and (i["card"], i["card_name"]) == card} for card in bad}


def cards():
    """This computer's graphics cards as the planner takes them, with the jobs each is marked for."""
    bad = marked()
    return [{"name": n, "mb": mb, "flagged_for": sorted(bad.get((i, n), ()))} for i, (n, mb) in enumerate(system.graphics_cards())]


def message(incident, is_marked):
    card = incident.get("card_name") or "the processor"
    if incident["type"] != "card_lost":
        return f"The {incident['kind']} server ({incident['model']}) crashed on {card}."
    text = f"The graphics card dropped: {card}, while running {incident['kind']} ({incident['model']})."
    if is_marked:
        return text + f" It has dropped more than once, so it is not used for {incident['kind']} until this computer restarts. It may need a reboot."
    return text + " The server was stopped; the next start tries again. If it keeps happening the computer may need a reboot."


def alerts():
    """What happened since this computer started, one entry per card and kind of job (the latest, with how often)."""
    bad, out = marked(), {}
    for i in _read()["incidents"]:
        key = (i["type"], i["kind"], i["card"], i["card_name"])
        is_marked = i["type"] == "card_lost" and i["kind"] in bad.get((i["card"], i["card_name"]), ())
        out[key] = {**{k: i[k] for k in ("id", "at", "type", "kind", "model", "card", "card_name", "boot")},
                    "count": out.get(key, {}).get("count", 0) + 1, "needs_reboot": is_marked, "message": message(i, is_marked)}
    return sorted(out.values(), key=lambda a: a["at"], reverse=True)


def clear():
    _write({**_read(), "incidents": []})
