"""Which server goes on which graphics card. Pure: it is given the cards, the running servers and the models,
so it can be tried on pretend hardware, and later fed the cards of another machine (from Muster).

A job says what is needed, not which program: "image" (make a picture), "vision" (look at a picture),
"text" (words only), "video", "music". A text job can be served by a running vision server, which also
answers plain questions, so a server that is already there is used before another is started."""
import functools
import math

from .common import Problem

JOBS = ("image", "vision", "text", "video", "music")
SERVED_BY = {"text": ("text", "vision")}   # a job, and the kinds of server that can do it (first is preferred)
TOLERANCE = 1.05                           # a card sold as 8 GB reports a little less
SPEED_MARGIN = 1.3                         # a card must be this much faster (measured) to win over a better fit of the model's memory


def split(cat, names):
    """What a caller typed -> (jobs, pins, others). A model name stands for its job, pinned to that model;
    anything else (the reasoning service, a program such as koboldcpp) is left as it is, in `others`."""
    jobs, pins, others = [], {}, []
    for name in names:
        if name in JOBS:
            jobs.append(name)
        elif name in cat["models"] and cat["models"][name]["kind"] in JOBS:
            jobs.append(cat["models"][name]["kind"])
            pins[cat["models"][name]["kind"]] = name
        else:
            others.append(name)
    return list(dict.fromkeys(jobs)), pins, others


def serving(job):
    return SERVED_BY.get(job, (job,))


def best_model(models, kind, card):
    """The best-ranked model of a kind that fits a card ({"mb", and "ram_mb" of its computer if the models differ by computer}):
    {name, gpu_mb, rank}, or None."""
    ram = card.get("ram_mb")
    fit = [m for m in models.get(kind, []) if m["gpu_mb"] <= card["mb"] * TOLERANCE and (ram is None or m.get("ram_mb", 0) <= ram * TOLERANCE)]
    return max(fit, key=lambda m: m["rank"], default=None)


def bucket(speed):
    """Speeds within SPEED_MARGIN of each other count as the same: only a clear difference should beat a better fit."""
    return math.floor(math.log(speed) / math.log(SPEED_MARGIN)) if speed and speed > 0 else None


def plan(jobs, cards, running, models, swap=False, pins=None):
    """jobs: job names, most important first. cards: [{"name", "mb", "flagged", "flagged_for", "speed"}] (a flagged card is not
    used; one with "flagged_for": ["image"] is not used for that kind of job only; speed, if measured, is {job: how fast this card does it}, higher is faster, and settles a tie).
    running: servers, each with "kind", "model" and "cards" (positions in `cards`). models: {kind: [{"name",
    "gpu_mb", "rank"}]} of what could be started. swap: servers nobody asked for may be stopped to make room
    (only as many as needed).
    pins: {job: model name}, when the caller needs one particular model (a model named instead of a job).
    Returns {"mode": "parallel" | "one_at_a_time", "concurrent": bool, "jobs": [...], "stop": [...]}.
    Each job has an "action": reuse (already running), start, deferred (fits only after another job's server
    is stopped: say so, and do it one at a time), or impossible (nothing installed fits any card)."""
    unknown = [j for j in jobs if j not in JOBS]
    if unknown:
        raise Problem(f"unknown job '{unknown[0]}'. Jobs: {', '.join(JOBS)}")
    jobs = list(dict.fromkeys(jobs))
    pins = pins or {}
    result, todo, kept = {}, [], set()
    for job in jobs:
        hit = next((s for kind in serving(job) for s in running
                    if s["kind"] == kind and (job not in pins or s["model"] == pins[job])), None)
        if hit:
            result[job] = {"job": job, "action": "reuse", "kind": hit["kind"], "model": hit["model"], "cards": hit.get("cards", [])}
            kept.add(id(hit))
        else:
            todo.append(job)
    holder = {c: s for s in running for c in s.get("cards", [])}
    usable = [i for i, c in enumerate(cards) if not c.get("flagged")]
    free = [i for i in usable if i not in holder]
    evictable = [i for i in usable if i in holder and id(holder[i]) not in kept] if swap else []

    def choices(job):   # {card: (kind, model)} for the cards this job could go on
        out = {}
        for card in free + evictable:
            if job in cards[card].get("flagged_for", ()):
                continue
            found = best_model(models if job not in pins else {job: [m for m in models.get(job, []) if m["name"] == pins[job]]},
                               job, cards[card])
            if found:
                out[card] = (job, found)
        return out
    options = {job: choices(job) for job in todo}

    def search(i, used, picked):
        if i == len(todo):
            yield picked
            return
        yield from search(i + 1, used, picked + [None])
        for card, found in options[todo[i]].items():
            if card not in used:
                yield from search(i + 1, used | {card}, picked + [(card, found)])

    def score(picked):
        made = [p is not None for p in picked]
        evicted = {id(holder[p[0]]) for p in picked if p and p[0] in holder}
        quality = [p[1][1]["rank"] if p else 0 for p in picked]   # in priority order: the first job gets the better model
        each = [cards[p[0]].get("speed", {}).get(job, 0) if p else 0 for job, p in zip(todo, picked)]
        fast = sum(each)
        waste = sum(cards[p[0]]["mb"] - p[1][1]["gpu_mb"] for p in picked if p)   # memory a card has beyond what its model needs
        # computers in use: those of the new servers and of the ones kept (cards of several computers can be planned together)
        spread = len({cards[p[0]].get("node") for p in picked if p} | {cards[c].get("node") for s in running if id(s) in kept for c in s.get("cards", [])})
        return (sum(made), made, -len(evicted), quality, fast, each, waste, spread)

    def compare(a, b):
        """Most jobs placed, then the first job's, fewest servers stopped, better models; then a clearly faster card (measured) wins;
        then fewer computers; then the card whose memory fits the model best (so a bigger card stays free for a bigger model);
        then raw speed."""
        sa, sb = score(a), score(b)
        for x, y in zip(sa[:4], sb[:4]):
            if x != y:
                return 1 if x > y else -1
        for x, y in zip(sa[5], sb[5]):   # per job, in priority order: only when both are measured and clearly different
            if x and y and max(x, y) / min(x, y) >= SPEED_MARGIN:
                return 1 if x > y else -1
        if sa[7] != sb[7]:   # fewer computers claimed
            return 1 if sa[7] < sb[7] else -1
        if sa[6] != sb[6]:
            return 1 if sa[6] < sb[6] else -1
        return (sa[4] > sb[4]) - (sa[4] < sb[4])
    best = max(search(0, frozenset(), []), key=functools.cmp_to_key(compare)) if todo else []
    ranks = dict(zip(todo, score(best)[3] if todo else []))

    stop = []
    for job, pick in zip(todo, best):
        if pick:
            card, (kind, model) = pick
            result[job] = {"job": job, "action": "start", "kind": kind, "model": model["name"], "cards": [card]}
            if card in holder and holder[card] not in stop:
                stop.append(holder[card])
            continue
        only = models if job not in pins else {job: [m for m in models.get(job, []) if m["name"] == pins[job]]}
        anywhere = [i for i in usable if job not in cards[i].get("flagged_for", ()) and best_model(only, job, cards[i])]
        if not anywhere:
            fits = bool(only.get(job)) and any(best_model(only, job, c) for c in cards)
            what = f"{pins[job]}" if job in pins else f"{job} model"
            why = (f"every card that could take {what} is flagged as faulty" if fits
                   else f"no installed {what} fits any graphics card" if only.get(job)
                   else f"{what} is not installed" if job in pins else f"no {job} model is installed")
            result[job] = {"job": job, "action": "impossible", "reason": why}
        else:
            who = sorted({s["model"] for i in anywhere for s in [holder.get(i)] if s} |
                         {result[j]["model"] for j in result if result[j]["action"] == "start" and set(result[j]["cards"]) & set(anywhere)})
            result[job] = {"job": job, "action": "deferred",
                           "reason": f"the card it fits ({', '.join(cards[i]['name'] for i in anywhere)}) is used by {', '.join(who) or 'another job'}"
                                     + ("" if swap else "; use: workbench use " + job + " to swap it in")}
    ordered = [result[j] for j in jobs]
    parallel = all(r["action"] in ("reuse", "start") for r in ordered)
    return {"mode": "parallel" if parallel else "one_at_a_time", "concurrent": parallel, "jobs": ordered,
            "stop": [{"model": s["model"], "kind": s["kind"]} for s in stop],
            "placed": sum(r["action"] in ("reuse", "start") for r in ordered),
            "quality": [ranks.get(j["job"], 0) for j in ordered], "speed": score(best)[4] if todo else 0}


def explain(cat, job, cards, ram_mb, pin=None):
    """Why this computer cannot do a job, in a way a person can act on. Returns (code, message, facts):
    no_card (no usable graphics card), too_small (no model of the job fits the biggest card, even if installed),
    not_installed (one would fit: install it), flagged (the cards that would do are flagged as faulty)."""
    usable = [c for c in cards if not c.get("flagged") and job not in c.get("flagged_for", ())]
    every = models_from(cat, lambda n: True, ram_mb)
    wanted = [m for m in every.get(job, []) if pin in (None, m["name"])]
    biggest = max((c["mb"] for c in usable), default=0)
    facts = {"job": job, "have_mb": biggest, "ram_mb": ram_mb, "cards": [c["name"] for c in cards]}
    if not cards:
        return ("no_card", f"This computer has no graphics card the workbench can use, so it cannot run {job} models on a card. "
                "A slow run on the processor is possible (workbench start --cpu), or use another computer.", facts)
    if cards and not usable:
        return ("flagged", f"Every graphics card here is marked as faulty{' for ' + job if any(job in c.get('flagged_for', ()) for c in cards) else ''}, so {job} is not run on them.", facts)
    if not wanted:
        need = min((m["gpu_mb"] for m in models_from(cat, lambda n: True, 10 ** 9).get(job, [])), default=0)
        return ("too_small", f"This computer cannot run {job} models: its biggest usable graphics card has {biggest / 1024:.0f} GB, "
                f"and the smallest {job} model needs about {need / 1024:.0f} GB. Another computer with a bigger card could "
                "(Muster can use one), or a slow run on the processor (workbench start --cpu).", {**facts, "needs_mb": need})
    fits = [m for m in wanted if m["gpu_mb"] <= biggest * TOLERANCE]
    if not fits:
        need = min(m["gpu_mb"] for m in wanted)
        return ("too_small", f"{pin or 'The smallest ' + job + ' model'} needs about {need / 1024:.0f} GB on a graphics card, and the biggest "
                f"usable one here has {biggest / 1024:.0f} GB.", {**facts, "needs_mb": need})
    best = max(fits, key=lambda m: m["rank"])["name"]
    return ("not_installed", f"No {job} model is installed. One that fits this computer: {best}. Run: workbench install {best}",
            {**facts, "suggest": best})


def models_from(cat, installed, ram_mb):
    """The installed models of each kind, as plan() wants them (what is only slower, or never recommended, is left out)."""
    out = {}
    for name, m in cat["models"].items():
        if m.get("never_recommend") or m["ram_mb"] > ram_mb * TOLERANCE or not installed(name):
            continue
        out.setdefault(m["kind"], []).append({"name": name, "gpu_mb": m["gpu_mb"], "rank": m["rank"], "ram_mb": m["ram_mb"]})
    return out
