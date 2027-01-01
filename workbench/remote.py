"""Run the jobs on another computer that Muster knows, and use them as if they were here.

Steps of `workbench remote start JOB...`:
  1. where: pick the machine (cluster.py); it is woken and claimed through Muster, so nobody else uses it meanwhile;
  2. copy this workbench's code to it (only if it changed) and let it download the models it is missing, itself;
  3. it plans and starts the servers on its own cards (the same `ensure` as here);
  4. each server's port is forwarded to the SAME port on this computer (ssh -L), so a program that looks for
     http://127.0.0.1:8190 finds the remote image server without knowing it is remote;
  5. a keep-alive renews the claim while the session lasts. `workbench remote stop` undoes all of it.
One session per computer; several can be open at once (the picture maker on one computer, the picture reader on another)."""
import hashlib
import io
import json
import os
import socket
import subprocess
from pathlib import Path
import sys
import tarfile
import time

from . import bench, catalog, cluster, plan, sync, system, packed
from .common import CACHE, ROOT, Problem, say

SESSION = CACHE / "remote.json"
FOLDER = "GenerativeWorkbench"           # in the home folder of the machine
LOG = CACHE / "logs"
CODE = ("workbench", "catalogs")         # folders sent; plus the start scripts below
TOP = ("workbench.sh", "README.md")
TEXT = (".py", ".toml", ".sh", ".txt", ".md", ".json")
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
CLAIM_SECONDS = 2 * 3600                 # renewed every third of it while the session lives


_FOLDERS = {}       # {machine: where the workbench is on it}, asked once


def folder(where):
    """The workbench's folder on the machine: in the home folder, or under Muster's root folder there when that computer's
    store-mode is require. Stops if Muster names a root that is not there now (its drive is not mounted)."""
    if where not in _FOLDERS:
        code, out = ssh(where, "~/muster/muster store --json 2>/dev/null")
        try:
            said = json.loads(out) if not code else {}
        except ValueError:      # no Muster there, or one without this command
            said = {}
        said = said if isinstance(said, dict) else {}
        if said.get("store") and said.get("available") is False:
            raise Problem(f"{where}: the folder Muster names for programs' files, {said['store']}, is not there. Is that drive mounted?")
        _FOLDERS[where] = f"{said['store']}/{FOLDER}" if said.get("store") and said.get("mode") == "require" else FOLDER
    return _FOLDERS[where]


# ---------------------------------------------------------------- the session on disk
def sessions():
    """{computer: session} of the open sessions. (A file written when only one session was possible is read as one.)"""
    try:
        data = json.loads(SESSION.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if isinstance(data, dict) and isinstance(data.get("sessions"), dict):
        return data["sessions"]
    return {data["node"]: data} if isinstance(data, dict) and data.get("node") else {}


def load(node=None):
    """The session on that computer, or (no name given) the first one; None if there is none."""
    found = sessions()
    return found.get(node) if node else next(iter(found.values()), None)


def _save(session, drop=None):
    """Store a session (kept by its computer's name), or with drop=NAME forget that computer's session."""
    found = sessions()
    if session is not None:
        found[session["node"]] = session
    found.pop(drop, None)
    SESSION.parent.mkdir(parents=True, exist_ok=True)
    if not found:
        SESSION.unlink(missing_ok=True)
    else:
        SESSION.write_text(json.dumps({"sessions": found}, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- ssh
def ssh(target, command, stdin=None, timeout=None, show_progress=False):
    """Run a shell command on the machine. Returns (exit code, output). show_progress: let its stderr through."""
    # Nothing to send: close stdin. A program started without a console (the calling program) hands ssh a stdin that never ends,
    # and ssh then waits on it forever.
    done = subprocess.run([*SSH, target, command], input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=None if show_progress else subprocess.PIPE, timeout=timeout)
    return done.returncode, done.stdout.decode("utf-8", "replace")


def target(node):
    user, host = cluster.node_address(node)
    return f"{user}@{host}"


def _text(path, data):
    return data.replace(b"\r\n", b"\n") if path.endswith(TEXT) else data


def package():
    """The workbench's code as a tar (always with Unix line endings, scripts runnable) and a hash of what is in it."""
    out, digest = io.BytesIO(), hashlib.sha256()
    files = [ROOT / name for name in TOP] + [p for folder in CODE for p in sorted((ROOT / folder).rglob("*"))
                                              if p.is_file() and "__pycache__" not in p.parts]
    scan = ROOT / "ModelScanner" / "triggerscan"   # its code only: a split trigger scan runs there (triggerfarm.py)
    files += sorted(p for p in scan.glob("*") if p.is_file() and p.suffix in TEXT + (".lock",))
    with tarfile.open(fileobj=out, mode="w") as tar:
        for path in files:
            name = path.relative_to(ROOT).as_posix()
            data = _text(name, path.read_bytes())
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), 0o755 if name.endswith(".sh") else 0o644, int(path.stat().st_mtime)
            tar.addfile(info, io.BytesIO(data))
            digest.update(name.encode() + b"\0" + data)
    return out.getvalue(), digest.hexdigest()


def deploy(where):
    """Copy the code to the machine unless it already has exactly this. Returns True if something was copied."""
    data, digest = package()
    there = folder(where)       # from the home folder, unless it is a full path
    code, have = ssh(where, f"cat {there}/.deployed 2>/dev/null")
    if code == 0 and have.strip() == digest:
        _place_storage(where)
        return False
    say("Copying the workbench to the machine ...")
    code, out = ssh(where, f"mkdir -p {there} && tar -xf - -C {there} && echo {digest} > {there}/.deployed", stdin=data)
    if code:
        raise Problem(f"could not copy the workbench to {where}: {out.strip() or 'ssh failed'}")
    _place_storage(where)
    return True


def _place_storage(where):
    """Before any model is copied there: let the machine move its model folders where its Muster line says (storage.py)."""
    if ssh(where, "grep -qs ' store=' ~/muster/nodes.conf")[0] == 0:
        run_there(where, ["storage"])


# The same test as system_linux.missing_requirements, run over there.
CARD_ACCESS = ('n=$(ls /dev/dri/renderD* 2>/dev/null | head -n 1); '
               'if command -v nvidia-smi >/dev/null 2>&1 || [ -z "$n" ] || { [ -r "$n" ] && [ -w "$n" ]; }; then echo fine; '
               'elif sudo -n usermod -aG render,video "$(id -un)" >/dev/null 2>&1; then echo added; else echo refused; fi')


def allow_card(where):
    """Let the account use the graphics card over there, if it may not yet and sudo asks no password (Muster's setup can
    allow that). Every later command is a new ssh login, so it has the new groups without anyone logging out. Where sudo
    wants a password nothing changes, and the machine's own `install` says what to run."""
    code, out = ssh(where, CARD_ACCESS)
    if code == 0 and out.strip() == "added":
        say(f"{where} was not allowed to use its graphics card: added the account to the render and video groups.")


def send_model(cat, where, name, own_model=False):
    """Put this computer's downloaded files of a model into the machine's download cache, so that its `install` finds them
    there and fetches nothing from the internet. A file it already has is not sent again; one this computer lacks, or that
    cannot be sent or arrives damaged, is left for the machine to download as before."""
    if "files" not in cat.get("models", {}).get(name, {}):
        return
    for entry in catalog.files_needed(cat, name, own_model).values():
        local = catalog.cached(entry)
        if catalog.packed(entry):   # send it rather than have the machine download it again
            try:
                packed.recall(cat, entry)
                packed.touch([entry])
            except Problem as problem:
                say(str(problem))
        if not local.is_file():
            continue
        try:
            sync.send(where, local, f"{folder(where)}/cache/models/{entry['sha256']}", local.name, entry["sha256"], ssh, sync.stream)
        except Problem as problem:
            say(f"{problem} It will be downloaded over there instead.")


def prepare(cat, where, job, pins, model_file):
    """Have the machine install what a job about to start needs. With the caller's own checkpoint, the named model's own
    file would never be loaded, so it is neither sent nor downloaded."""
    name = job["model"]
    own = bool(model_file) and name in pins.values() and cat.get("models", {}).get(name, {}).get("kind") in ("image", "video")
    send_model(cat, where, name, own)
    run_there(where, ["install", name, *(["--own-model"] if own else [])])


def run_there(where, args, timeout=None):
    """Run a workbench command on the machine; returns its --json answer. Its progress shows here."""
    quoted = " ".join("'" + a.replace("'", "'\\''") + "'" for a in args)
    # Vulkan: the programs are downloaded ready-made (no compiling), and the choice of card (plan.py, engines.py) names
    # Vulkan devices. WORKBENCH_BACKEND=cuda on the machine's own command line still overrides it.
    code, out = ssh(where, f"cd {folder(where)} && WORKBENCH_BACKEND=${{WORKBENCH_BACKEND:-vulkan}} ./workbench.sh {quoted} --json",
                    timeout=timeout, show_progress=True)
    try:
        data = json.loads(out)
    except ValueError:
        raise Problem(f"{where}: workbench {' '.join(args)} gave no answer (exit {code}).")
    if not data.get("ok"):
        raise Problem(f"{where}: {data.get('error', 'failed')}")
    return data


# ---------------------------------------------------------------- tunnels
def port_free(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) != 0


def open_tunnel(where, port, wait=15, local=None):
    """Forward 127.0.0.1:local here (the same number as `port` unless another is given) to 127.0.0.1:port on the machine.
    Returns the tunnel's record: "port" is the one here, "remote_port" is the machine's (only written when they differ)."""
    local = local or port
    if not port_free(local):
        raise Problem(f"port {local} is already in use on this computer, so the remote server cannot be reached there. "
                      "Stop what uses it (a local server? workbench stop).")
    LOG.mkdir(parents=True, exist_ok=True)
    pid = system.start_detached([*SSH, "-N", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=30",
                                 "-L", f"127.0.0.1:{local}:127.0.0.1:{port}", where], LOG / f"tunnel-{local}.log", ROOT)
    record = {"port": local, "pid": pid, "started_at": system.process_started_at(pid), **({"remote_port": port} if local != port else {})}
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if not port_free(local):
            return record
        if system.process_started_at(pid) != record["started_at"]:
            break
        time.sleep(0.3)
    close(record)
    raise Problem(f"the tunnel for port {local} did not open. See {LOG / f'tunnel-{local}.log'}")


# Several computers can each run a server of the same kind (several picture makers). The first is reached on the kind's usual port
# here (8190 for images); the others on the next free numbers after it, so a program that knows only 8190 still finds a working one.
def _port_of(server):
    return int(server["url"].rsplit(":", 1)[1])


def _reserved_ports(cat):
    """Ports that belong to a kind of server or a program of the catalog (an extra tunnel must not take one)."""
    return {int(x["port"]) for group in ("kinds", "apps") for x in (cat.get(group) or {}).values() if isinstance(x, dict) and x.get("port")}


def _local_port(cat, remote_port, spread):
    if not spread:
        return remote_port                      # as before: the same number here; open_tunnel refuses when it is taken
    used = {t["port"] for one in sessions().values() for t in one["tunnels"]}
    if remote_port not in used and port_free(remote_port):
        return remote_port
    reserved = _reserved_ports(cat)
    for port in range(remote_port + 1, remote_port + 10):
        if port not in used and port not in reserved and port_free(port):
            return port
    raise Problem(f"no free port near {remote_port} on this computer for another server of that kind.")


def _with_local(server, tunnel):
    """The server as seen from here: its address is the tunnel's port; the machine's own address is kept as remote_url."""
    if tunnel["port"] == _port_of(server):
        return server
    return {**server, "url": server["url"].rsplit(":", 1)[0] + f":{tunnel['port']}", "remote_url": server["url"]}


def _tunnel_for(session, server):
    return next((t for t in session["tunnels"] if t.get("remote_port", t["port"]) == _port_of(server)), None)


def _localize(session, servers):
    return [_with_local(x, _tunnel_for(session, x)) if _tunnel_for(session, x) else x for x in servers]


def _bring(cat, session, where, servers, spread=False):
    """Open a tunnel for every server that has none yet (saving the session after each), and return the servers with their addresses here."""
    out = []
    for server in servers:
        tunnel = _tunnel_for(session, server)
        if not tunnel:
            remote_port = _port_of(server)
            local = _local_port(cat, remote_port, spread)
            tunnel = open_tunnel(where, remote_port) if local == remote_port else open_tunnel(where, remote_port, local=local)
            session["tunnels"].append(tunnel)
            _save(session)
        out.append(_with_local(server, tunnel))
    return out


def tunnel_alive(record):
    return system.process_started_at(record["pid"]) == record.get("started_at") and not port_free(record["port"])


def repair_tunnels(open_one=None, alive=None, node=None):
    """Reopen any tunnel of the session that died (the network dropped, the machine restarted ssh...). Returns the ports reopened.
    A port that a local program has taken meanwhile is left alone and reported in the session's "tunnel_errors"."""
    session = load(node)
    if not session or not session.get("target"):
        return []
    open_one, alive, fixed, errors = open_one or open_tunnel, alive or tunnel_alive, [], {}
    for i, record in enumerate(session["tunnels"]):
        if alive(record):
            continue
        close(record)
        try:
            remote_port = record.get("remote_port", record["port"])
            session["tunnels"][i] = (open_one(session["target"], remote_port) if remote_port == record["port"]
                                     else open_one(session["target"], remote_port, local=record["port"]))
            fixed.append(record["port"])
        except Problem as problem:
            errors[str(record["port"])] = str(problem)
    session["tunnel_errors"] = errors
    if fixed or errors != (load(session["node"]) or {}).get("tunnel_errors", {}):
        _save(session)
    return fixed


def close(record):
    """Stop a background process we started (never one that has since been replaced by another with the same id)."""
    if record.get("pid") and system.process_started_at(record["pid"]) == record.get("started_at"):
        system.kill(record["pid"])


# ---------------------------------------------------------------- the session
def start(cat, names, node=None, ttl=CLAIM_SECONDS, keep_free=1.5, model_file=None, lora_dir=None, extra="", spread=False):
    """Start the jobs on a machine and bring them here. Returns the session (with the servers' local addresses).
    names: jobs, or model names (that model is used for its job). model_file, lora_dir, extra: your own checkpoint,
    LoRA folder and server options for the image or video job; the files are copied to the machine once."""
    jobs, pins, others = plan.split(cat, names)
    if others:
        raise Problem(f"{others[0]} cannot run on another machine yet: use jobs ({', '.join(plan.JOBS)}) or model names.")
    for path, folder in ((model_file, False), (lora_dir, True)):
        if path and not (Path(path).expanduser().is_dir() if folder else Path(path).expanduser().is_file()):
            raise Problem(f"{path} is not a {'folder' if folder else 'file'}.")
    if load(node) if node else load():   # that computer already has a session (or, with no computer named, the one there is): add to it
        return update(cat, names, model_file, lora_dir, extra, keep_free, node=node, spread=spread)
    found, note = cluster.machines()
    ranked = [o for o in cluster.options(cat, jobs, found, bench.load(), pins) if not o["local"]]
    if node:
        ranked = [o for o in ranked if o["node"] == node]
        if ranked and ranked[0].get("blocked"):
            raise Problem(f"{node} is not used: {ranked[0]['blocked']}")
        if not ranked:
            raise Problem(f"{node} is not a machine with a usable graphics card (see: workbench where {' '.join(jobs)}).")
    chosen, question = cluster.choose(ranked, jobs)
    if question:   # the best machine is off and a slower one is on: the user's answer decides
        raise Problem(question["text"] + f"\n  Answer with: {question['answer_with']}  then try again.")
    if not chosen["plan"]["placed"]:
        raise Problem("no machine can run these jobs: " + "; ".join(j.get("reason", "") for j in chosen["plan"]["jobs"] if j["action"] == "impossible"))
    name = chosen["node"]
    say(f"Using {name}" + (" (switched off: waking it)" if not chosen["online"] else ""))
    woke = cluster.call("wake", name, timeout=600)
    # the job name has no spaces: the Windows shim hands its arguments on as plain words
    claim = cluster.call("claim", name, "-j", "workbench-" + "-".join(jobs), "-t", str(ttl), allow_failure=True)
    if not claim.get("ok"):
        held = claim.get("holder") or {}
        raise Problem(f"{name} could not be claimed ({claim.get('reason', 'unknown')}" + (f", held by {held.get('owner')} for {held.get('job')}" if held else "") + ").")
    session = {"node": name, "jobs": jobs, "ttl_s": ttl, "claimed_at": int(time.time()), "woke": bool(woke), "servers": [],
               "tunnels": [], "keepalive": None, "target": None}
    _save(session)   # saved first, so an interrupted start can still be undone with: workbench remote stop
    try:
        where = session["target"] = target(name)
        _save(session)   # so that a failure from here on can still stop what it started over there
        deploy(where)
        allow_card(where)
        for j in chosen["plan"]["jobs"]:
            if j["action"] == "start":   # what this computer has is sent; the machine downloads the rest
                prepare(cat, where, j, pins, model_file)
        own = _own_args(where, model_file, lora_dir, extra)
        answer = run_there(where, ["ensure", *names, "--keep-free", str(keep_free), *own])
        session["servers"] = _bring(cat, session, where, answer["servers"], spread)
        session["waiting"] = answer.get("waiting", [])
        session["concurrent"] = answer.get("concurrent", True)
        LOG.mkdir(parents=True, exist_ok=True)
        pid = system.start_detached([sys.executable, "-B", "-m", "workbench.keepalive", name, str(ttl)], LOG / "keepalive.log", ROOT)
        session["keepalive"] = {"pid": pid, "started_at": system.process_started_at(pid)}
        _save(session)
    except BaseException:
        stop(node=name, quiet=True)
        raise
    return session


def _own_args(where, model_file, lora_dir, extra):
    own = []   # your own files, copied once (kept there by hash), then named by their place over there
    if model_file:
        own += ["--model-file", sync.model_file(where, Path(model_file).expanduser().resolve(), ssh, base=folder(where))]
    if lora_dir:
        own += ["--lora-dir", sync.lora_folder(where, Path(lora_dir).expanduser().resolve(), ssh, base=folder(where))[0]]
    if extra:
        own += [f"--extra={extra}"]
    return own


def update(cat, names, model_file=None, lora_dir=None, extra="", keep_free=1.5, node=None, spread=False):
    """The session already exists: have the machine run these jobs too (stopping one of its servers if a card is needed,
    never one asked for in this call), with your own files if given, and bring any new port here."""
    session = load(node)
    if not session:
        raise Problem(f"there is no session on {node}.")
    jobs, pins, others = plan.split(cat, names)
    if others:
        raise Problem(f"{others[0]} cannot run on another machine yet: use jobs ({', '.join(plan.JOBS)}) or model names.")
    where = session["target"]
    # what it would start (given what already runs over there, with swapping allowed): get those models there first
    found, _ = cluster.machines()
    here = [m for m in found if m["node"] == session["node"] and not m["local"]]
    if here:
        running = run_there(where, ["status"])["running"]
        planned = cluster.options(cat, jobs, here, bench.load(), pins, running={session["node"]: running}, swap=True)[0]["plan"]
        for j in planned["jobs"]:
            if j["action"] == "start":
                prepare(cat, where, j, pins, model_file)
    own = _own_args(where, model_file, lora_dir, extra)
    answer = run_there(where, ["ensure", "--swap", *names, "--keep-free", str(keep_free), *own])
    now = run_there(where, ["status"])["running"]
    brought = _bring(cat, session, where, answer["servers"], spread)
    session["servers"] = _localize(session, [{**s, "job": s["kind"]} for s in now])
    session["jobs"] = list(dict.fromkeys(session["jobs"] + jobs))
    session["waiting"], session["concurrent"] = answer.get("waiting", []), answer.get("concurrent", True)
    _save(session)
    return {**session, "servers": brought}


def running_there():
    """{computer: servers} for each open session, asked over there (a computer that does not answer counts as having none)."""
    out = {}
    for node, session in sessions().items():
        try:
            out[node] = run_there(session["target"], ["status"], timeout=60)["running"]
        except (Problem, subprocess.TimeoutExpired, OSError):
            out[node] = []
    return out


def run_parts(cat, parts, pins=None, keep_free=1.5, model_file=None, lora_dir=None, extra="", ttl=CLAIM_SECONDS, measure=True, spread=False):
    """Start, or add to, the session on each computer of the parts ([{"node", "jobs"}], from cluster.assign). Your own checkpoint,
    LoRA folder and options go to the computer that makes pictures or video. Returns {"where": names, "servers": [...], "nodes": [...]}:
    the servers of the jobs asked for, each with its computer."""
    pins, found, nodes = pins or {}, [], []
    for part in parts:
        names = [pins.get(j, j) for j in part["jobs"]]
        own = any(j in ("image", "video") for j in part["jobs"])
        opts = dict(keep_free=keep_free, model_file=model_file if own else None, lora_dir=lora_dir if own else None, extra=extra if own else "", spread=spread)
        if load(part["node"]):
            session = update(cat, names, node=part["node"], **opts)
        else:
            session = start(cat, names, node=part["node"], ttl=ttl, **opts)
        nodes.append(part["node"])
        found += [{**s, "node": part["node"]} for s in session["servers"] if not any(s["url"] == f["url"] for f in found)]
    if measure and not os.environ.get("WORKBENCH_NO_MEASURE"):
        measure_new(found)
    return {"where": ", ".join(nodes), "servers": found, "nodes": nodes}


def spread(cat, job, limit=None, keep_free=1.5, model_file=None, lora_dir=None, extra="", ttl=CLAIM_SECONDS, measure=True, pins=None):
    """One server of this job on EVERY other computer that can run it right now (awake, nobody else's, card not flagged), best first,
    each reached on its own port here (see _local_port). limit: at most this many computers. Returns what run_parts returns."""
    found, _ = cluster.machines()
    held = running_there()
    remotes = [m for m in found if not m["local"]]
    options = cluster.options(cat, [job], remotes, bench.load(), pins, running=held, swap=True)
    usable = [o for o in options if o["online"] and o["plan"]["placed"] and (not o.get("claimed_by") or o["node"] in held)]
    if limit:
        usable = usable[:limit]
    if not usable:
        raise Problem(f"no other computer can run {job} right now (see: workbench where {job}).")
    parts = [{"node": o["node"], "jobs": [job]} for o in usable]
    done = {"where": "", "servers": [], "nodes": []}
    for part in parts:      # one computer at a time: each start may wake, claim, copy models and measure, and one failing must not undo the others
        try:
            one = run_parts(cat, [part], pins, keep_free=keep_free, model_file=model_file, lora_dir=lora_dir, extra=extra, ttl=ttl, measure=False, spread=True)
        except Problem as problem:
            say(f"{part['node']} was left out: {problem}")
            continue
        done["servers"] += one["servers"]
        done["nodes"] += one["nodes"]
    if not done["servers"]:
        raise Problem(f"none of the computers that could run {job} could be started.")
    done["where"] = ", ".join(done["nodes"])
    if measure and not os.environ.get("WORKBENCH_NO_MEASURE"):
        measure_new(done["servers"])
    return done


def measure_new(found, results=None):
    """The first time a card of a computer runs a job, time the standard task on it (through the tunnel, a few seconds; the picture task
    is slower on an old card) and write it in Muster's shared notebook, so that every later choice, and every other tool, can use it.
    Never fails the job: the numbers are a help."""
    results = bench.load() if results is None else results
    machines = None
    for s in found:
        job = s.get("kind") or s.get("job")
        names = s.get("card_names") or []
        if job not in bench.TASKS or len(names) != 1:
            continue
        if machines is None:
            machines = {m["node"]: m for m in cluster.machines()[0]}
        card = cluster.profile_card(machines.get(s["node"], {}), (s.get("cards") or [None])[0], names[0])   # the name Muster's profile uses
        if bench.known(s["node"], card, job, results):
            continue
        try:
            say(f"First time {card} on {s['node']} runs {job}: measuring its speed (once) ...")
            score = bench.measure(job, s["url"])
            bench.record(card, job, s.get("model", ""), score, node=s["node"], backend=s.get("backend") or os.environ.get("WORKBENCH_BACKEND", "vulkan"),
                         note=f"measured by the workbench at the first start of {s.get('model', job)} on this card")
            say(f"  {score:.2f} {bench.TASKS[job][1]}")
        except Exception as error:   # a number we could not take changes nothing
            say(f"  could not measure ({error}); the choice goes on without it")


def stop_kind(kind, node=None):
    """Stop one kind of server over there (on whichever computer runs it, or only on `node`); the machine stays claimed (the tunnel
    stays too, and answers nothing)."""
    open_ones = {n: s for n, s in sessions().items() if node in (None, n)}
    having = [s for s in open_ones.values() if any(x.get("kind") == kind or x.get("job") == kind for x in s["servers"])]
    for session in having or list(open_ones.values()):
        run_there(session["target"], ["stop", kind])
        session["servers"] = [s for s in session["servers"] if s.get("kind") != kind and s.get("job") != kind]
        _save(session)


def _stop_one(session, quiet):
    problems = []
    if session.get("target"):
        from . import fleet          # (fleet uses this module)
        fleet.collect(session["node"], session["target"], watching=False)   # what happened since the last look
    for record in session.get("tunnels", []) + ([session["keepalive"]] if session.get("keepalive") else []):
        close(record)
    if session.get("target"):
        try:
            run_there(session["target"], ["stop"], timeout=120)
        except (Problem, subprocess.TimeoutExpired, OSError) as error:
            problems.append(f"could not stop the servers on {session['node']}: {error}")
    released = cluster.call("release", session["node"], allow_failure=True)
    if not released.get("ok"):
        problems.append(f"the claim on {session['node']} was not released: {released}")
    if problems and not quiet:
        say("NOTE: " + "; ".join(problems))
    _save(None, drop=session["node"])
    return {**session, "problems": problems}


def stop(node=None, quiet=False):
    """Close the tunnels and keep-alive, stop the servers on the machine(s), and release the claim(s): one computer's session if
    named, else all. Returns what was undone (for several: "node" lists them, "sessions" has each), None if there was nothing."""
    chosen = [s for n, s in sessions().items() if node in (None, n)]
    if not chosen:
        return None
    done = [_stop_one(s, quiet) for s in chosen]
    if len(done) == 1:
        return done[0]
    return {"node": ", ".join(d["node"] for d in done), "sessions": done, "problems": [p for d in done for p in d["problems"]]}


def _alive(record):
    return bool(record) and system.process_started_at(record["pid"]) == record.get("started_at")


def _status_of(session):
    return {**session, "tunnels_alive": {str(t["port"]): _alive(t) for t in session["tunnels"]}, "keepalive_alive": _alive(session.get("keepalive")),
            "claim_ends_in_s": max(0, session["claimed_at"] + session["ttl_s"] - int(time.time()))}


def status():
    """The session(s), with whether each tunnel and the keep-alive are still alive; None if there is none. With several computers:
    "node" lists them, "servers" and "tunnels_alive" are all together, and "sessions" has each one's own status."""
    each = [_status_of(s) for s in sessions().values()]
    if not each:
        return None
    if len(each) == 1:
        return {**each[0], "sessions": each}
    return {"node": ", ".join(e["node"] for e in each), "jobs": [j for e in each for j in e["jobs"]],
            "servers": [x for e in each for x in e["servers"]], "tunnels_alive": {p: a for e in each for p, a in e["tunnels_alive"].items()},
            "keepalive_alive": all(e["keepalive_alive"] for e in each), "claim_ends_in_s": min(e["claim_ends_in_s"] for e in each),
            "waiting": [w for e in each for w in e.get("waiting", [])], "sessions": each}


def mark_renewed(ttl, node=None):
    """The claim's clock started again just now."""
    session = load(node)
    if session:
        session["claimed_at"], session["ttl_s"] = int(time.time()), ttl
        _save(session)
