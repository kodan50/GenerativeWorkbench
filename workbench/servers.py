"""Start, watch and stop the servers this workbench launched. It never touches any other process."""
import json
import re
import socket
import sys
import time
from pathlib import Path
import urllib.request

from . import apps, catalog, engines, health, packed, ram, reason, sessions, system, watch
from .common import ROOT, STATE, Problem, say


def running():
    """Our servers that are still alive. Dead ones are forgotten."""
    try:
        servers = json.loads(STATE.read_text())
    except (OSError, ValueError):
        return []
    alive = [s for s in servers if system.process_started_at(s["pid"]) == s["started_at"]]
    if alive != servers:
        _save(alive)
    return alive


def _save(servers):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    temp = STATE.with_suffix(".tmp")
    temp.write_text(json.dumps(servers, indent=2))
    temp.replace(STATE)


def forget_session(name):
    """A running server stops belonging to this session, so that stopping it saves nothing."""
    current = running()
    for server in current:
        if server.get("session") == name:
            del server["session"]
    _save(current)


def _port_busy(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _lan_address():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))   # sends nothing; only picks the network interface
            return s.getsockname()[0]
        except OSError:
            return socket.gethostname()


def pick_model(cat, wanted, own_model=False):
    """wanted: a model name, or a kind ('image', 'vision') for the best installed one of it.
    own_model: the caller brings the checkpoint, so a named model needs no model file of its own."""
    if wanted not in cat["kinds"]:
        catalog.model(cat, wanted)
        if not catalog.installed(cat, wanted, own_model):
            raise Problem(f"{wanted} is not installed. Run: workbench install {wanted}")
        return wanted
    have = [n for n in catalog.of_kind(cat, wanted) if catalog.installed(cat, n)]
    if not have:
        raise Problem(f"no {wanted} model is installed. Run: workbench install {wanted}")
    return have[-1]


def card_env(kind, cards, cpu):
    """Environment a kind of program needs because of the graphics card ('nvidia_env' in its catalog)."""
    if cpu or not any("nvidia" in name.lower() for name, _ in cards):
        return {}
    return dict(kind.get("nvidia_env", {}))


def place(cards, running_servers, wanted_card=None, split=False, marked=()):
    """Which graphics cards a new server gets, as positions in `cards` ([(name, MB)]). A card runs one server:
    the cards that running servers hold are not offered. wanted_card: the position the caller asked for.
    split: a text model that may spread over every free card. marked: positions of cards that keep dropping (health.py),
    used only when asked for by number. Raises Problem when nothing is free."""
    taken = {i for s in running_servers for i in s.get("cards", [])}
    free = [i for i in range(len(cards)) if i not in taken and i not in marked]
    if wanted_card is not None:
        if not 0 <= wanted_card < len(cards):
            raise Problem(f"there is no card {wanted_card}; the cards are 0 to {len(cards) - 1} (see: workbench cards).")
        if wanted_card in taken:
            holder = next(s for s in running_servers if wanted_card in s.get("cards", []))
            raise Problem(f"card {wanted_card} ({cards[wanted_card][0]}) is used by {holder['model']}. Stop it first: workbench stop {holder['kind']}")
        return [wanted_card]
    if not free:
        if marked and not taken:
            raise Problem("the graphics card dropped more than once and is not used until the computer restarts "
                          "(see: workbench health; --clear to use it anyway).", code="flagged")
        if not cards:
            raise Problem("no graphics card found. Use --cpu (slow).")
        holders = ", ".join(sorted({s["model"] for s in running_servers if s.get("cards")}))
        raise Problem(f"every graphics card is in use by {holders}. Stop it first: workbench stop")
    if split and len(free) > 1:
        return free
    return [max(free, key=lambda i: cards[i][1])]


def start(cat, wanted="image", lan=False, cpu=False, keep_free=1.5, timeout=600, file=None, context=None, extra="",
          use=None, model_file=None, lora_dir=None, card=None, session=None, owner=None):
    """Start a server and wait until it answers. Returns (server, was already running).
    file: part of a model file's name, for a program that is started with one.
    context: how much working memory to give a text model, instead of the catalog's amount.
    extra: more options for the model server, added after the catalog's.
    keep_free: it is stopped if less than this many GB of RAM stays free; 0 to not watch.
    use: for 'reason', the text model it works with (default: the best installed one).
    model_file, lora_dir: for an image or video model, your own checkpoint instead of the catalog's,
    and a folder of LoRAs. One path each, so spaces in them need no quotes.
    card: the position of the graphics card to use (workbench cards lists them); by default a free one,
    the largest. Servers of different kinds run side by side, each on cards of its own.
    session: for a text model, keep its working memory on disk under this name (see sessions.py); owner: the
    program the session belongs to."""
    reasoning = wanted == "reason"
    if use and not reasoning:
        raise Problem("--with is for the reasoning service: workbench start reason --with MODEL")
    if (model_file or lora_dir) and (reasoning or wanted in cat["apps"]):
        raise Problem("--model-file and --lora-dir are for image and video models.")
    if model_file:
        model_file = Path(model_file).expanduser().resolve()
        if not model_file.is_file():
            raise Problem(f"{model_file} is not a file.")
    if lora_dir:
        lora_dir = Path(lora_dir).expanduser().resolve()
        if not lora_dir.is_dir():
            raise Problem(f"{lora_dir} is not a folder.")
    if file and "pick" not in cat["apps"].get(wanted, {}):
        raise Problem(f"{wanted} does not take a model file.")
    current = running()
    server = next((x for x in current if wanted in (x["kind"], x["model"])), None)
    if server:
        if lan and not server["lan"]:
            raise Problem("it is running for this computer only. Stop it first, then start with --lan.")
        if reasoning and use in cat["models"] and use != server.get("backend_model"):
            raise Problem(f"it is running with {server.get('backend_model')}. Stop it first: workbench stop")
        if file and apps.pick_file(cat, server["model"], file).name != server.get("file"):
            raise Problem(f"it is running with {server.get('file')}. Stop it first: workbench stop")
        for given, key in ((model_file, "model_file"), (lora_dir, "lora_dir")):
            if given and str(given) != server.get(key):
                raise Problem(f"it is running with {server.get(key) or 'the catalog default'}. Stop it first: workbench stop")
        if context and server.get("context", 0) < context:
            raise Problem(f"{server['model']} is running with less working memory than this needs. Stop it first: workbench stop")
        if session and server.get("session") != session:
            raise Problem(f"{server['model']} is running without session {session}. Stop it first: workbench stop")
        return server, True
    # Programs (koboldcpp ...) choose their own card, so they run alone. Nothing is stopped unasked.
    alone = next((x for x in current if x.get("exclusive")), None) or (current[0] if current and wanted in cat["apps"] else None)
    if alone:
        raise Problem(f"{alone['model']} is running and uses the graphics card by itself. Stop it first: workbench stop")

    host = "0.0.0.0" if lan else "127.0.0.1"
    if wanted in cat["apps"]:
        name = kind = wanted
        if not apps.installed(cat, name):
            raise Problem(f"{name} is not installed. Run: workbench install {name}")
        app = apps.get(cat, name)
        if "needs" in app and not catalog.installed(cat, app["needs"]):
            raise Problem(f"{name} needs the {app['needs']} model. Run: workbench install {app['needs']}")
        port, ready, area = app["port"], app["ready"], catalog.ROOT / app["folder"]
    else:
        name = pick_model(cat, use or "text" if reasoning else wanted, bool(model_file))
        if reasoning and catalog.model(cat, name)["kind"] != "text":
            raise Problem("the reasoning service needs a text model.")
        settings = catalog.model(cat, name)
        if context:
            settings = {**settings, "options": re.sub(r"--ctx-size \d+", f"--ctx-size {context}", settings["options"])}
        if extra:
            settings = {**settings, "options": f"{settings['options']} {extra}"}
        kind = settings["kind"]
        if session and (reasoning or kind != "text"):
            raise Problem("--session is for text models.")
        if (model_file or lora_dir) and kind not in ("image", "video"):
            raise Problem("--model-file and --lora-dir are for image and video models.")
        port, ready, area = cat["kinds"][kind]["port"], cat["kinds"][kind]["ready"], catalog.area(cat, kind)
        if reasoning:
            port, ready = reason.PORT, "/health"
    if session and name in cat["apps"]:
        raise Problem("--session is for text models.")
    if name in cat["apps"]:
        packed.ready_app(cat, name)
    model = apps.pick_file(cat, name, file) if "pick" in cat["apps"].get(name, {}) else None
    label = "reason" if reasoning else kind
    clash = next((x for x in current if x["kind"] == label), None)
    if clash:   # one server of each kind: they share a port, and a front end looks for them by kind
        raise Problem(f"{clash['model']} is running. Stop it first: workbench stop {clash['kind']}")
    every = system.graphics_cards()
    bad = {i for (i, name), kinds in health.marked().items() if i < len(every) and every[i][0] == name
           and ("text" if kind == "reason" else kind) in kinds}
    if cpu:
        chosen = []
    elif name in cat["apps"]:
        chosen = place(every, current, card, marked=bad)[:1] if every else []
    else:
        chosen = place(every, current, card, split=kind == "text" and card is None and ram.all_cards(), marked=bad) if every else []
    if _port_busy(port):
        raise Problem(f"port {port} is in use by something the workbench did not start.")
    if system.ram_free_mb() < keep_free * 1024:
        raise Problem(f"less than {keep_free:g} GB of RAM is free. Close some programs, or use --keep-free 0.")
    if ram.lacks_shared(cat, name):
        say(f"NOTE: parts of {name} are too big for this card and will fail unless shared graphics memory is on "
            "(menu 7, or: workbench shared on).")
    if name in cat["models"]:
        packed.ready(cat, name, bool(model_file))
    watch.NOTE.unlink(missing_ok=True)
    logs = area / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / "server.log"
    if name in cat["apps"]:
        command, env, folder = apps.command(cat, name, host, port, cpu, model)
    else:
        paths = {option: catalog.installed_path(cat, e) for option, e in catalog.files(cat, name).items()}
        program = catalog.program_path(cat, kind)
        more = []
        saved = False
        if session:
            used = re.findall(r"--ctx-size (\d+)", settings["options"])
            _, saved = sessions.prepare(cat, session, name, int(used[-1]) if used else None, owner)
            more += sessions.options(session)
        if model_file:   # instead of the catalog's own model file; its VAE and the rest stay
            slot = "model" if "model" in paths else "diffusion-model" if "diffusion-model" in paths else None
            if not slot:
                raise Problem(f"{name} has no single model file to replace. Pick an SD or SDXL model, e.g. sdxl.")
            paths[slot] = model_file
        if lora_dir:
            more += ["--lora-model-dir", str(lora_dir)]
        command = engines.command(program, cat["kinds"][kind], settings, paths, host, port, cpu, more, cards=chosen)
        env, folder = {**ram.shared_env(), **card_env(cat["kinds"][kind], [every[i] for i in chosen], cpu)}, program.parent
        if reasoning:   # the model server hides behind the service, on a port of its own
            inner_port = reason.free_port()
            inner = engines.command(program, cat["kinds"][kind], settings, paths, "127.0.0.1", inner_port, cpu, cards=chosen)
            command = [sys.executable, "-B", "-m", "workbench.reason", "--host", host, "--port", str(port),
                       "--backend-port", str(inner_port), "--backend-cwd", str(folder), "--model", name,
                       "--backend-command", json.dumps(inner)]
            folder = ROOT
    pid = system.start_detached(command, log, folder, env)
    server = {"kind": "reason" if reasoning else kind, "model": "reason" if reasoning else name, "pid": pid,
              "started_at": system.process_started_at(pid),
              "url": f"http://127.0.0.1:{port}", "port": port, "lan": lan, "log": str(log), "keep_free_gb": keep_free,
              "cards": chosen, "card_names": [every[i][0] for i in chosen]}
    if name in cat["apps"]:
        server["exclusive"] = True
    if reasoning:
        server["backend_model"] = name
    if session:
        server["session"] = session
    if catalog.backend(kind) == "cuda":
        server["backend"] = "cuda"
    if model_file:
        server["model_file"] = str(model_file)
    if lora_dir:
        server["lora_dir"] = str(lora_dir)
    if model:
        server["file"] = model.name
    elif name in cat["models"]:
        used = re.findall(r"--ctx-size (\d+)", settings["options"])
        if used:   # the last one wins, as it does for llama.cpp
            server["context"] = int(used[-1])
    if lan:
        server["lan_url"] = f"http://{_lan_address()}:{port}"
    _save([*current, server])   # saved before waiting, so that an interrupted start can still be stopped
    seen = {"kind": server["kind"], "model": server["model"], "card": chosen[0] if chosen else None,
            "card_name": every[chosen[0]][0] if chosen else None}
    system.start_detached([sys.executable, "-B", "-m", "workbench.watch", str(pid), str(server["started_at"]),
                           str(keep_free), str(log), json.dumps(seen)], logs / "watch.log", ROOT)

    say(f"Starting {'the reasoning service with ' + name if reasoning else name}" + (f" with {model.name}" if model else ""), end="")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if system.process_started_at(pid) != server["started_at"]:
            _save([x for x in running() if x["pid"] != pid])
            time.sleep(1)   # the watcher writes its note just after stopping the server
            if watch.NOTE.exists():
                raise Problem("\n" + watch.NOTE.read_text(encoding="utf-8"))
            tail = "\n".join(log.read_text(errors="replace").splitlines()[-20:])
            raise Problem(f"\nthe server exited. Last lines of {log}:\n{tail}")
        try:
            urllib.request.urlopen(server["url"] + ready, timeout=2).close()
            say(" ready")
            if session and saved:
                server["restored_tokens"] = sessions.restore(server["url"], session)
                _save([*current, server])
            if name in cat["apps"]:
                try:
                    added = apps.share_models(cat, name, server["url"])
                    if added:
                        say(f"Adding {added} of your models to it; they appear there shortly.")
                except (OSError, ValueError, KeyError) as error:
                    say(f"NOTE: your models could not be added to it: {error}")
            return server, False
        except OSError:
            say(".", end="")
            time.sleep(1)
    stop(server["kind"])   # only this one: other servers keep running
    raise Problem(f"\nno answer after {timeout} seconds, so it was stopped. See {log}")


def save_session(server):
    """Save a running server's session. A failure is reported and never stops the caller."""
    try:
        tokens = sessions.save(server)
    except (OSError, ValueError, KeyError, Problem) as error:
        say(f"NOTE: session {server['session']} was not saved: {error}")
        return None
    if tokens:
        say(f"Saved session {server['session']} ({tokens} tokens).")
    return tokens


def stop(kind=None):
    """Stop the servers we started (of one kind, or all), saving their sessions first. Returns what was stopped."""
    stopped = [s for s in running() if kind in (None, s["kind"])]
    for server in stopped:
        if "session" in server:
            save_session(server)
        health.expect_stop(server["pid"], server["started_at"])
        system.kill(server["pid"])
    ports = [int(s["url"].rsplit(":", 1)[1]) for s in stopped]
    pids = {s["pid"] for s in stopped}
    for _ in range(150):
        # The port can stay open for a moment after the process is reported gone.
        if not any(s["pid"] in pids for s in running()) and not any(map(_port_busy, ports)):
            return stopped
        time.sleep(0.2)
    raise Problem("the server did not stop.")
