"""How fast each graphics card does each job, measured with a small standard task. Two places keep the numbers:
  - cache/benchmarks.json, by the card's name (a result for a "Quadro P4000" is a hint for every computer that has one);
  - Muster's shared notebook (`muster notes`), by machine AND card, so that every install of the workbench, and other tools,
    can read what was measured on that very machine (a capped clock makes the same card name slower there).
Only the planner's tie-breaks use them, so a missing result changes nothing; memory decides what fits."""
import base64
import json
import time
import urllib.request

from . import catalog, servers, system
from .common import CACHE, Problem, say

FILE = CACHE / "benchmarks.json"
IMAGE_TASK = {"prompt": "a lighthouse on a cliff at sunset", "negative_prompt": "", "width": 512, "height": 512, "seed": 1,
              "batch_count": 1, "output_format": "png",
              "sample_params": {"sample_method": "euler_a", "sample_steps": 8, "guidance": {"txt_cfg": 5.0}}}
CHAT_TASK = {"messages": [{"role": "user", "content": "Write a short story about a lighthouse keeper. Keep going until told to stop."}],
             "max_tokens": 64, "temperature": 0.8}
UNITS = {"image": "steps per second at 512x512", "text": "tokens per second", "vision": "tokens per second"}
TOOL = "workbench"
# the notebook's labels: WHAT was measured, in words another tool could use for the same work (see Muster's README)
TASKS = {"image": ("image-512x512-8steps", "steps/s"), "text": ("text-64tokens", "tokens/s"), "vision": ("vision-64tokens", "tokens/s")}
_NOTEBOOK = {}   # per process: the notebook's entries, fetched once


def _own():
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def b64(text):
    return "b64:" + base64.b64encode(str(text).encode("utf-8")).decode("ascii")   # survives the Windows shim and ssh


def notebook(refresh=False):
    """What this workbench wrote in Muster's shared notebook, as {"node/card": {job: {score, unit, model, at, note}}}, the newest
    entry of each. {} if Muster is not there: the notebook is a help, never a need."""
    if _NOTEBOOK and not refresh:
        return _NOTEBOOK["entries"]
    from . import cluster
    found = {}
    try:
        entries = cluster.call("notes", "list", "--tool", TOOL, "--limit", "500", timeout=60)["notes"]
    except Problem:
        entries = []
    jobs = {label: job for job, (label, _) in TASKS.items()}
    for e in entries:   # newest first: the first one seen for a machine, card and job is the one that counts
        job = jobs.get(e.get("task"))
        if job and e.get("node") and e.get("card"):
            found.setdefault(f"{e['node']}/{e['card']}", {}).setdefault(
                job, {"score": e["value"], "unit": e.get("unit", ""), "at": e.get("at"), "model": e.get("cond", ""), "note": e.get("note", "")})
    _NOTEBOOK["entries"] = found
    return found


def load():
    """Everything known: this install's results by card name, plus the notebook's by "machine/card" (see speeds)."""
    return {**_own(), **notebook()}


def save(results):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")


def speeds(card_name, results=None, node=None):
    """{job: score} measured for this card on this machine if the notebook has it, else for a card of this name anywhere
    (empty if none)."""
    results = load() if results is None else results
    found = {**results.get(card_name, {}), **(results.get(f"{node}/{card_name}", {}) if node else {})}
    return {job: entry["score"] for job, entry in found.items()}


def known(node, card_name, job, results=None):
    """The entry for this job on this machine's card, or None: has it been measured there?"""
    return (load() if results is None else results).get(f"{node}/{card_name}", {}).get(job)


def tell(node, card_name, job, results=None):
    """A sentence about the measurement that steers a choice, for the person to see ('' if there is none)."""
    entry = known(node, card_name, job, results)
    if not entry:
        return ""
    when = time.strftime("%Y-%m-%d", time.localtime(entry["at"])) if entry.get("at") else "earlier"
    return f"{job} on {node}'s {card_name}: {entry['score']:g} {entry.get('unit') or UNITS.get(job, '')} (measured {when})"


def record(card_name, job, model, score, results=None, node=None, backend="", note=""):
    """Keep a result here (by card name) and, if a machine is given, in Muster's notebook (by machine and card)."""
    results = _own() if results is None else results
    results.setdefault(card_name, {})[job] = {"model": model, "score": round(score, 3), "unit": UNITS[job],
                                              "at": time.strftime("%Y-%m-%d %H:%M")}
    save(results)
    if node and job in TASKS:
        label, unit = TASKS[job]
        from . import cluster
        try:
            cluster.call("notes", "add", "--tool", b64(TOOL), "--task", b64(label), "--node", node, "--card", b64(card_name),
                         "--value", f"{score:.3f}", "--unit", b64(unit), "--cond", b64(f"{model}" + (f", {backend}" if backend else "")),
                         "--note", b64(note or f"measured by the workbench with the standard {job} task"), timeout=60)
            _NOTEBOOK.clear()   # fetched again next time
        except Problem:
            pass   # the notebook is a help: a failure to write it never fails the job
    return results


def _json(request, opener, timeout=120):
    with opener(request, timeout=timeout) as response:
        return json.loads(response.read())


def measure(job, url, opener=urllib.request.urlopen, clock=time.monotonic, sleep=time.sleep, limit=420, keep=None):
    """Time one standard task on a running server (after one warm-up, which loads the model). Returns the score.
    Gives up after `limit` seconds in all (a card that has hung must not hold up whoever asked for the server).
    keep: where to save the timed picture, to see that it is a picture."""
    begun = clock()
    for timed in (False, True):
        started = clock()
        if job == "image":
            sub = _json(urllib.request.Request(url + "/sdcpp/v1/img_gen", json.dumps(IMAGE_TASK).encode(),
                                               {"Content-Type": "application/json"}), opener)
            while True:
                sleep(0.5)
                done = _json(url + sub["poll_url"], opener)
                if done.get("status") in ("completed", "failed", "cancelled"):
                    break
                if clock() - begun > limit:
                    raise Problem(f"the measurement took longer than {limit} s, so it was given up (is the card working?)")
            if done["status"] != "completed":
                raise Problem(f"the image server reported: {done.get('error') or done['status']}")
            work = IMAGE_TASK["sample_params"]["sample_steps"]
        elif job in ("text", "vision"):
            reply = _json(urllib.request.Request(url + "/v1/chat/completions", json.dumps(CHAT_TASK).encode(),
                                                 {"Content-Type": "application/json"}), opener)
            work = reply.get("usage", {}).get("completion_tokens", 0)
        else:
            raise Problem(f"no benchmark for {job} yet.")
        seconds = clock() - started
        if timed:
            if keep and job == "image":
                image = done.get("result", {}).get("images", [None])[0]
                data = image.get("b64_json") if isinstance(image, dict) else image
                if data:
                    keep.parent.mkdir(parents=True, exist_ok=True)
                    keep.write_bytes(base64.b64decode(data))
            if seconds <= 0 or not work:
                raise Problem("the server answered, but nothing could be measured.")
            return work / seconds


def run(cat, job, card):
    """Start the smallest installed model of this job on one card, measure it, stop it. Returns (model, score)."""
    if job not in UNITS:
        raise Problem(f"no benchmark for {job} yet (jobs: {', '.join(UNITS)}).")
    model = next((n for n in catalog.of_kind(cat, job) if catalog.installed(cat, n)), None)
    if not model:
        raise Problem(f"no {job} model is installed. Run: workbench install {job}")
    every = system.graphics_cards()
    say(f"Measuring {job} on {every[card][0]} with {model} ...")
    server, already = servers.start(cat, model, card=card, keep_free=0)
    if already:   # it may be on another card, so the number would belong to the wrong card
        raise Problem(f"{server['model']} is already running. Stop it first: workbench stop {server['kind']}")
    try:
        score = measure(job, server["url"])
    finally:
        servers.stop(server["kind"])
    record(every[card][0], job, model, score)
    return model, score
