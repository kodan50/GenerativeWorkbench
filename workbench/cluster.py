"""Which computer should run a set of jobs? Asks Muster what each machine has (its graphics cards, memory, whether it
is on, whether a card is flagged as faulty) and plans the jobs against each one. This computer counts as a machine too.
Muster only states facts; the planner (plan.py) decides what a card can do."""
import json
import os
import shutil
import subprocess
from pathlib import Path

from . import bench, catalog, health, plan, system
from .common import CACHE, Problem

ANSWERS = CACHE / "answers.json"      # what the user decided when the workbench asked
MIN_CARD_MB = 2000                    # smaller than this is built-in graphics


def muster_command():
    """The muster program: $WORKBENCH_MUSTER, else on the PATH, else ~/muster/muster. None if there is none."""
    given = os.environ.get("WORKBENCH_MUSTER")
    spots = [Path.home() / "muster" / "muster"]
    if os.environ.get("LOCALAPPDATA"):   # where Muster's Windows installer puts it, for a program started before the PATH changed
        spots.append(Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Muster" / "muster.cmd")
    return given or shutil.which("muster") or next((str(p) for p in spots if p.exists()), None)


def call(*args, timeout=120, allow_failure=False):
    """Run muster with --json and return what it says. allow_failure: hand back an {"ok": false, ...} answer instead of raising
    (claim, renew and release say why in it)."""
    program = muster_command()
    if not program:
        raise Problem("Muster is not installed here (see Muster's install/ folder), so only this computer can be used.")
    try:
        done = subprocess.run([program, *args, "--json"], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        if not done.stdout.strip():
            raise Problem(_silence(args, done))
        data = json.loads(done.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        raise Problem(f"muster {' '.join(args)} did not answer: {error}")
    if not data.get("ok") and not allow_failure:
        raise Problem(f"muster {' '.join(args)}: {data.get('error', 'failed')}")
    return data


def _silence(args, done):
    """What to say when muster printed nothing. On Windows muster runs on the gateway over ssh, and ssh ends with 255
    when it cannot get there; what it says on its error output is the reason."""
    lines = (done.stderr or "").strip().splitlines()
    why = lines[-1].strip() if lines else f"it ended with code {done.returncode}"
    if done.returncode == 255:
        return f"Muster's gateway can't be reached ({why}). Check that the gateway computer is on and connected."
    return f"muster {' '.join(args)} gave no answer: {why}"


def node_address(name):
    """(user, host) of a Muster machine."""
    for n in call("list")["nodes"]:
        if n["name"] == name:
            return n["user"], n["host"]
    raise Problem(f"Muster does not know a machine called {name}.")


def cards_of(profile):
    """[{name, mb, flagged, flagged_for}] from a Muster profile; cards without a known memory size (built-in graphics) are left out.
    `flagged` is for every job. `flagged_for` lists the kinds of job a flag limited with `muster flag --for` covers (a card can be
    fine for text and vision and faulty for images); the profile's list of flags is read for them, because Muster only sets the
    plain `flagged` of a card for a flag that covers everything."""
    flags = profile.get("flags") or []
    out = []
    for position, g in enumerate(profile.get("gpus", [])):
        if not ((g.get("mem_mb") or 0) >= MIN_CARD_MB and _can_compute(g["name"])):
            continue
        whole, kinds = bool(g.get("flagged")), set()
        for f in flags:
            if f.get("gpu") is not None and int(f["gpu"]) != position:     # a flag with no card number covers the whole machine
                continue
            if f.get("for") and "storage" in f["for"]:     # nothing can be put there: the whole computer, for the workbench
                whole = True
            elif f.get("for"):
                kinds |= {str(k) for k in f["for"]}
            else:
                whole = True
        out.append({"name": g["name"], "mb": g["mem_mb"], "flagged": whole, "flagged_for": sorted(kinds), "driver": g.get("driver", "")})
    return out


def _can_compute(name):
    """Only NVIDIA and AMD cards run the model servers (as the workbench does on this computer). Built-in Intel graphics and
    video chips do not count, even when an old cached profile gives them a memory size."""
    text = name.lower()
    return any(word in text for word in ("nvidia", "geforce", "quadro", "tesla", "rtx", "gtx", "amd", "radeon", "ati "))


def profile_card(machine, position, server_name):
    """The name Muster's profile gives a card, for a card a server reports by position and by its own (often shorter) name: the notebook
    and the planner must use one name for one card. The card at that position if the names overlap, else any card whose name overlaps."""
    cards = machine.get("cards", [])
    low = server_name.lower()
    fits = lambda c: low in c["name"].lower() or c["name"].lower() in low
    if position is not None and 0 <= position < len(cards) and fits(cards[position]):
        return cards[position]["name"]
    return next((c["name"] for c in cards if fits(c)), server_name)


def here():
    """This computer, as a machine."""
    return {"node": "this computer", "local": True, "online": True, "ram_mb": system.ram_mb(), "prio": 0,
            "cards": health.cards()}


BY = "workbench"        # the name the workbench puts on its flags (one word: the Windows shim passes nothing else on)


def _storage_flags(profile):
    return [f for f in profile.get("flags") or [] if "storage" in (f.get("for") or [])]


def check_storage(profiles):
    """Flag a computer whose Muster root folder is not there, so that no program puts files on it, and clear our own flag once
    the folder is back (that is cheap to check; flags of others stay until they are cleared)."""
    for p in profiles:
        if not p.get("online") or p.get("store_ok") is None:
            continue
        try:
            if p["store_ok"] is False and not _storage_flags(p):
                answer = call("flag", p["name"], "--for", "storage", "--by", BY, "--reason", "storage-not-available", allow_failure=True)
                if answer.get("ok"):
                    p.setdefault("flags", []).append({"id": answer["id"], "gpu": None, "for": ["storage"], "by": BY, "reason": "storage-not-available"})
            elif p["store_ok"]:
                for flag in [f for f in _storage_flags(p) if f.get("by") == BY]:
                    if call("unflag", p["name"], flag["id"], "--by", BY, allow_failure=True).get("ok"):
                        p["flags"].remove(flag)
        except Problem:
            pass        # the next look tries again


def _blocked(profile):
    """Why no files can be put on this computer, or None."""
    if profile.get("store") and profile.get("store_ok") is False:
        return f"its folder for programs' files, {profile['store']}, is not there (is the drive mounted?)"
    found = _storage_flags(profile)
    return f"it is flagged for storage by {found[0].get('by')}: {found[0].get('reason')} (muster flags {profile['name']})" if found else None


def remote(profile):
    blocked = _blocked(profile)
    cards = cards_of(profile)
    if blocked:
        cards = [{**c, "flagged": True} for c in cards]
    return {"blocked": blocked, "node": profile["name"], "local": False, "online": bool(profile.get("online")), "ram_mb": profile.get("ram_mb") or 0,
            "prio": profile.get("prio", 0), "wake": profile.get("wol") != "no", "cached": bool(profile.get("cached")),
            "cards": cards}


def machines(skip=()):
    """This computer and every Muster machine that has at least one usable card."""
    found = [here()]
    try:
        names = [n["name"] for n in call("list")["nodes"] if not n.get("down")]
        profiles = call("profile", *names, timeout=300)["nodes"] if names else []
        from . import fleet          # (fleet uses this module)
        if fleet.load():             # a restarted computer gets its card back before the choice is made
            fleet.review({p["name"] for p in profiles if p.get("online")})
            profiles = call("profile", *names, timeout=300)["nodes"]
        check_storage(profiles)
    except Problem as problem:
        return found, f"{problem} Only this computer was considered."
    claims = {}
    try:   # who holds which machine right now (a machine held by someone else cannot be used, whatever its cards)
        claims = {n["name"]: (n.get("claim") or {}).get("owner") for n in call("status", timeout=90)["nodes"] if n.get("state") == "claimed"}
    except Problem:
        pass
    found += [{**m, "claimed_by": claims.get(m["node"])} for m in map(remote, profiles) if m["cards"] and m["node"] not in skip]
    return found, ""


COMPANIONS = ("image", "vision")   # what is usually wanted beside a job: pictures, and a reader of them


def options(cat, jobs, found, results=None, pins=None, running=None, swap=False):
    """A plan for the jobs on each machine, best first. A remote machine is planned with every model it has memory for
    (they would be copied to it first); this computer only with what is installed."""
    out = []
    for m in found:
        have = (lambda n: catalog.installed(cat, n)) if m["local"] else (lambda n: True)
        cards = [{**c, "speed": bench.speeds(c["name"], results, None if m["local"] else m["node"])} for c in m["cards"]]
        held = running.get(m["node"], []) if isinstance(running, dict) else (running or []) if m["local"] else []
        models = plan.models_from(cat, have, m["ram_mb"])
        ours = isinstance(running, dict) and m["node"] in running   # a machine we hold a session on is claimed by us
        if m.get("claimed_by") and not ours:   # held by someone else: nothing can be placed on it
            cards = []
        result = plan.plan(jobs, cards, held, models, swap=swap, pins=pins)
        # room to grow: could the usual companions (a picture maker, a picture reader) also run here, beside these jobs?
        more = [j for j in COMPANIONS if j not in jobs]
        room = plan.plan(list(jobs) + more, cards, held, models, swap=swap, pins=pins)["placed"] if more else result["placed"]
        out.append({**m, "plan": result, "room": room, "scored": cards, "needs_models_copied": not m["local"]})
    # speeds only separate machines when every machine that can do the jobs has a measurement (an unknown one might be faster)
    usable = [o for o in out if o["plan"]["placed"]]
    judge = bool(usable) and all(o["plan"]["speed"] for o in usable)
    def speed_of(o):
        b = plan.bucket(o["plan"]["speed"]) if judge else None
        return -10 ** 6 if b is None else b
    out.sort(key=lambda o: (o["plan"]["placed"], o["plan"]["concurrent"], o["plan"]["quality"], speed_of(o), o["room"],
                            o["online"], -len(o["cards"]), o["local"], o["prio"], o["node"]), reverse=True)
    return out


def pool(cat, jobs, found, results=None, pins=None, running=None, swap=True):
    """Plan the jobs over the cards of SEVERAL computers at once (found: remote machines; running: {computer: servers}).
    Returns {"plan": plan.plan's answer, with cards as numbers in "slots", "slots": [{node, pos, name, mb, ...}],
    "parts": {computer: [job entries that run there]}}."""
    slots = []
    for m in found:
        for i, c in enumerate(m["cards"]):
            if not c.get("flagged"):
                slots.append({**c, "node": m["node"], "pos": i, "ram_mb": m["ram_mb"], "speed": bench.speeds(c["name"], results, m["node"])})
    held = []
    for node, there in (running or {}).items():
        for s in there:
            held.append({**s, "cards": [k for k, sl in enumerate(slots) if sl["node"] == node and sl["pos"] in s.get("cards", [])]})
    result = plan.plan(jobs, slots, held, plan.models_from(cat, lambda n: True, 10 ** 9), swap=swap, pins=pins)
    parts = {}
    for j in result["jobs"]:
        if j["action"] in ("start", "reuse") and j.get("cards"):
            parts.setdefault(slots[j["cards"][0]]["node"], []).append(j)
    return {"plan": result, "slots": slots, "parts": parts}


def _speeds_of(jobs, cards):
    """{job: speed} of each placed job, from the cards it is on (cards: the list the job's card numbers index)."""
    return {j["job"]: cards[j["cards"][0]].get("speed", {}).get(j["job"]) for j in jobs if j.get("cards") and j["action"] in ("start", "reuse")}


def _clearly_better(p, p_cards, q, q_cards):
    """Is plan p worth a second computer: more jobs placed, all at once where q cannot, or (measured on every job) clearly faster on some
    job and not clearly slower on another? A bigger model alone is not: that is not worth claiming another machine."""
    if p["placed"] != q["placed"]:
        return p["placed"] > q["placed"]
    if p["concurrent"] != q["concurrent"]:
        return p["concurrent"]
    a, b = _speeds_of(p["jobs"], p_cards), _speeds_of(q["jobs"], q_cards)
    if not a or set(a) != set(b) or not all(a.values()) or not all(b.values()):
        return False
    ratios = [a[j] / b[j] for j in a]
    return max(ratios) >= plan.SPEED_MARGIN and min(ratios) > 1 / plan.SPEED_MARGIN


def assign(cat, jobs, found, results=None, pins=None, running_here=None, running_there=None):
    """Where the jobs run. running_here: servers on this computer; running_there: {computer: servers} of the open sessions.
    Returns {"question": ...} (the best machine is off: ask), or {"local": True}, or {"parts": [{"node", "jobs": [...]}], "why": [...]}:
    one computer, or several when one cannot hold the jobs all at once or the cards of two are clearly better than any one's."""
    running_there = running_there or {}
    ranked = options(cat, jobs, found, results, pins, running={"this computer": running_here or [], **running_there}, swap=True)
    pick, question = choose(ranked, jobs)
    if question:
        return {"question": question}
    if pick["local"]:   # (when no computer can do better, this one answers, and says why it cannot)
        return {"local": True, "pick": pick}
    reachable = [m for m in found if not m["local"] and m["cards"] and (m["node"] in running_there or (m["online"] and not m.get("claimed_by")))]
    split = pool(cat, jobs, reachable, results, pins, running_there) if len(reachable) >= 2 else None
    use_pool = split and len(split["parts"]) >= 1 and (
        bool(running_there) or (len(split["parts"]) >= 2 and _clearly_better(split["plan"], split["slots"], pick["plan"], pick["scored"])))
    why = []
    if use_pool:
        parts = [{"node": n, "jobs": [j["job"] for j in js]} for n, js in split["parts"].items()]
        for sl, j in ((split["slots"][e["cards"][0]], e) for js in split["parts"].values() for e in js):
            note = bench.tell(sl["node"], sl["name"], j["job"], results)
            if note:
                why.append(note)
        return {"parts": parts, "why": why, "plan": split["plan"], "split": len(parts) > 1}
    for j in pick["plan"]["jobs"]:
        if j["action"] in ("start", "reuse") and j.get("cards"):
            note = bench.tell(pick["node"], pick["scored"][j["cards"][0]]["name"], j["job"], results)
            if note:
                why.append(note)
    return {"parts": [{"node": pick["node"], "jobs": list(dict.fromkeys(jobs))}], "why": why, "plan": pick["plan"], "split": False}


def load_answers():
    try:
        return json.loads(ANSWERS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def answer(question_id, value):
    answers = {**load_answers(), question_id: value}
    ANSWERS.parent.mkdir(parents=True, exist_ok=True)
    ANSWERS.write_text(json.dumps(answers, indent=2), encoding="utf-8")


def choose(ranked, jobs):
    """(the machine to use, a question for the user or None). The best machine wins, but if it is switched off while
    another that is on can do the jobs less well (not all at once, or fewer of them), waking it costs power and
    time, so the user is asked once; the answer is remembered for this set of jobs and machines."""
    if not ranked:
        raise Problem("no machine has a graphics card that can be used.")
    best = ranked[0]
    if best["online"] or best["plan"]["placed"] == 0:
        return best, None
    on = next((o for o in ranked if o["online"] and o["plan"]["placed"] > 0), None)
    if on is None or (on["plan"]["placed"], on["plan"]["concurrent"]) == (best["plan"]["placed"], best["plan"]["concurrent"]):
        return (on or best), None
    qid = "wake:" + ",".join(sorted(set(jobs))) + ":" + ",".join(sorted([best["node"], on["node"]]))
    saved = load_answers().get(qid)
    if saved in (best["node"], on["node"]):
        return (best if saved == best["node"] else on), None
    how = "all at once" if best["plan"]["concurrent"] else "one at a time"
    now = "all at once" if on["plan"]["concurrent"] else "one at a time"
    question = {"id": qid, "text": f"{best['node']} is off but could run these jobs {how}; {on['node']} is on and would run "
                f"{on['plan']['placed']} of {len(jobs)} {now}. Wake {best['node']}?",
                "options": [{"value": best["node"], "label": f"wake {best['node']}"}, {"value": on["node"], "label": f"use {on['node']} now"}],
                "answer_with": f"workbench answer \"{qid}\" NODE"}
    return on, question
