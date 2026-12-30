"""One look at every computer the workbench can use: which are on, who holds them, which servers run where.

For a program (the calling program's Computers page) and for a person (`workbench computers`). Nothing here changes anything."""
from . import cluster, fleet, health, remote, servers
from .common import Problem

FIELDS = ("kind", "model", "url", "remote_url", "port", "card_names", "lan")


def slim(server, alive=None):
    out = {k: server[k] for k in FIELDS if k in server}
    if "port" not in out and server.get("url"):
        out["port"] = int(server["url"].rsplit(":", 1)[1])
    if alive is not None:
        out["tunnel_alive"] = alive
    return out


def overview(with_cards=False):
    """{"muster": bool, "this_computer": {"servers": [...]}, "computers": [...], "error"?}. `muster` is False when Muster is not installed here
    (a program then shows nothing about computers). with_cards also asks Muster for each computer's cards and fault flags (slower)."""
    out = {"muster": False, "this_computer": {"servers": [slim(s) for s in servers.running()]}, "computers": [],
           "alerts": alerts()}
    if not cluster.muster_command():
        return out
    out["muster"] = True
    try:
        nodes = cluster.call("status", timeout=90)["nodes"]
    except Problem as problem:
        return {**out, "error": str(problem)}
    status = remote.status()
    ours = {e["node"]: e for e in (status["sessions"] if status else [])}
    profiles = {}
    if with_cards:
        try:
            profiles = {p["name"]: p for p in cluster.call("profile", *[n["name"] for n in nodes], timeout=300)["nodes"]}
        except Problem:
            pass
    for n in nodes:
        session = ours.get(n["name"])
        claim = n.get("claim") or {}
        entry = {"node": n["name"], "state": n.get("state"), "load": n.get("load"), "gateway": bool(n.get("self")),
                 "held_by": claim.get("owner") if claim else None, "held_for": claim.get("job") if claim else None,
                 "ours": bool(session), "servers": [], "claim_ends_in_s": session["claim_ends_in_s"] if session else None,
                 "keepalive_alive": session["keepalive_alive"] if session else None}
        if session:
            entry["servers"] = [slim(x, session["tunnels_alive"].get(x["url"].rsplit(":", 1)[1], False)) for x in session["servers"]]
        profile = profiles.get(n["name"])
        if profile:
            entry["cards"] = [{"name": c["name"], "mb": c["mb"], "flagged": c["flagged"], "flagged_for": c["flagged_for"]} for c in cluster.cards_of(profile)]
            entry["flags"] = [{"id": f.get("id"), "gpu": f.get("gpu"), "for": f.get("for") or [], "reason": f.get("reason")} for f in profile.get("flags") or []]
        out["computers"].append(entry)
    return out


def alerts():
    """Dropped cards, crashes and frozen computers, here and on the others: for a program to show, or to note."""
    return [{**a, "node": "this computer"} for a in health.alerts()] + fleet.alerts()


def lines(data):
    """The overview as text."""
    if not data["muster"]:
        return "Muster is not installed here: only this computer is used."
    text = ["This computer: " + (", ".join(f"{s['kind']} {s['model']} ({s['url']})" for s in data["this_computer"]["servers"]) or "no server running")]
    for c in data["computers"]:
        who = f", held by {c['held_by']}" + (f" for {c['held_for']}" if c["held_for"] else "") if c["held_by"] and not c["ours"] else ""
        text.append(f"{c['node']}: {c['state']}{' (ours)' if c['ours'] else ''}{who}" + (f", load {c['load']}" if c.get("load") is not None else "")
                    + "".join(f"\n    {s['kind']} {s['model']} at {s['url']}" + ("" if s.get("tunnel_alive", True) else "  (TUNNEL DOWN)") for s in c["servers"]))
    text += [f"ALERT {a['node']}: {a['message']}" for a in data.get("alerts", [])]
    if data.get("error"):
        text.append(data["error"])
    return "\n".join(text)
