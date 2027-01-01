"""Command line. With no command it opens the menu. Commands never ask questions."""
import argparse
import json
import os
import sys
from pathlib import Path

from . import addons, agents, apps, bench, catalog, cluster, computers, errors, health, install, menu, modelfile, plan, pool, ram, remote, servers, sessions, system, triggers, update, watch, sync, tune, packed, download_all, storage
from .common import Problem, say


def parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="output a program can read")
    top = argparse.ArgumentParser(prog="workbench", description=__doc__)
    sub = top.add_subparsers(dest="command")
    add = lambda name, text: sub.add_parser(name, help=text, parents=[common])
    add("list", "what can be installed, and what is")
    p = add("storage", "move models to the folder Muster names for a computer (muster store; Linux), and show where they are")
    p.add_argument("--on", metavar="NODE", help="another computer that Muster knows, instead of this one")
    add("errors", "the error codes a program can get (with --json: for programs)")
    p = add("update", "bring this copy of the program up to date from its git repository (models and pictures are never touched)")
    p.add_argument("--check", action="store_true", help="only look: say whether a newer version exists, change nothing")
    p.add_argument("--status", action="store_true", help="how the last update ended (an installed copy finishes after this command has ended)")
    p.add_argument("--branch", metavar="NAME", help="follow this branch instead of the one this copy came from")
    p.add_argument("--repo", metavar="URL", help="get it from this repository (only needed when the copy does not know where it came from)")
    p = add("install", "download and set up")
    p.add_argument("model", help="a model or program name, or image, video, vision or text for the recommended model (reason: the text model)")
    p.add_argument("--own-model", action="store_true", help="image or video: skip the model file itself; you will start it with --model-file")
    p = add("start", "start a server, wait until ready, print its address")
    p.add_argument("model", nargs="?", default="image", help="a model or program name, or image, video, vision, text or reason")
    p.add_argument("--lan", action="store_true", help="reachable from your network (there is no password)")
    p.add_argument("--cpu", action="store_true", help="do not use the graphics card")
    p.add_argument("--extra", metavar="OPTIONS", default="", help="more options for the model server, for trying things")
    p.add_argument("--model-file", metavar="PATH", help="image or video: use this checkpoint instead of the catalog's (one path; spaces are fine)")
    p.add_argument("--lora-dir", metavar="PATH", help="image or video: a folder of LoRAs (one path; spaces are fine)")
    p.add_argument("--file", metavar="NAME", help="koboldcpp: the model file to chat with (part of its name is enough)")
    p.add_argument("--session", metavar="NAME", help="text: keep the model's working memory on disk under this name, and restore it")
    p.add_argument("--owner", metavar="APP", help="with --session: the program it belongs to")
    p.add_argument("--context", type=int, metavar="TOKENS", help="text: working memory, instead of the catalog's amount")
    p.add_argument("--with", dest="use", metavar="MODEL", help="reason: the text model it works with (default: the best you have)")
    p.add_argument("--keep-free", type=float, default=1.5, metavar="GB",
                   help="stop the server if less RAM than this stays free (default: 1.5; 0: do not watch)")
    p.add_argument("--card", type=int, metavar="N", help="use this graphics card (numbers: workbench cards); default: a free one, the largest")
    p = add("plan", "show where these jobs would run (which model on which card) without starting anything")
    p.add_argument("jobs", nargs="+", metavar="JOB", help="image, vision (needs a picture as input), text (words only), video or music; most important first")
    p.add_argument("--swap", action="store_true", help="allow stopping a server nobody asked for, to make room")
    p = add("where", "which computer (this one, or one Muster knows) should run these jobs; asks nothing, returns a question if it is not clear")
    p.add_argument("jobs", nargs="+", metavar="JOB", help="image, vision, text, video or music; most important first")
    p.add_argument("--here", action="store_true", help="do not ask Muster; only this computer")
    p = add("answer", "answer a question that 'where' returned")
    p.add_argument("id")
    p.add_argument("value")
    p = add("remote", "run jobs on another computer that Muster knows (start | status | stop); its servers appear on this computer's own ports")
    p.add_argument("action", choices=["start", "status", "stop"])
    p.add_argument("jobs", nargs="*", metavar="JOB", help="start: image, vision, text, video or music; most important first")
    p.add_argument("--on", metavar="NODE", help="start: use this machine instead of the best one; stop: only this machine's session")
    p.add_argument("--model-file", metavar="PATH", help="start, image or video: your own checkpoint (copied to the machine once)")
    p.add_argument("--lora-dir", metavar="PATH", help="start, image or video: a folder of LoRAs (copied to the machine once)")
    p.add_argument("--extra", metavar="OPTIONS", default="", help="start, image or video: more options for the model server (write --extra=--option)")
    p.add_argument("--hours", type=float, default=2, help="start: how long Muster holds the machine without a renewal (default: 2; it is renewed while the session lives)")
    p = add("bench", "time each free graphics card on a standard task, so ties between cards can be settled by speed")
    p.add_argument("jobs", nargs="*", metavar="JOB", help="image, text or vision (default: every kind that has an installed model)")
    p.add_argument("--card", type=int, metavar="N", help="only this card")
    p = add("tune", "try another build of the image program before trusting it: make it, time it against the usual one, switch to it")
    p.add_argument("--build", choices=["cuda"], help="first make this build beside the usual program (Linux, NVIDIA card, nvcc)")
    p.add_argument("--use", choices=["cuda", "usual"], help="switch this computer's image servers to this build (nothing is timed)")
    p.add_argument("--model", metavar="NAME", help="the model to time with (default: the best installed image model)")
    p.add_argument("--model-file", metavar="PATH", help="your own checkpoint")
    p.add_argument("--try", dest="tries", action="append", default=[], metavar="OPTIONS", help="also time with these server options (write --try=--option; may be repeated)")
    p.add_argument("--card", type=int, metavar="N", help="use this graphics card")
    p.add_argument("--on", metavar="NODE", help="do it on another computer that Muster knows")
    p = add("get", "what a program such as the calling program calls: servers for these jobs, wherever they fit (here, or on a computer Muster knows), swapping when a card is needed; prints their addresses")
    p.add_argument("names", nargs="+", metavar="JOB", help="jobs (image, vision, text, video, music), or model names (that model is used for its job)")
    p.add_argument("--model-file", metavar="PATH", help="image or video: your own checkpoint")
    p.add_argument("--lora-dir", metavar="PATH", help="image or video: a folder of LoRAs")
    p.add_argument("--extra", metavar="OPTIONS", default="", help="image or video: more options for the model server (write --extra=--option)")
    p.add_argument("--keep-free", type=float, default=1.5, metavar="GB", help="as for start")
    p.add_argument("--local", action="store_true", help="only this computer")
    p.add_argument("--spread", action="store_true", help="one job only (image, say): a server on EVERY computer that can run it, this one included, each at its own address "
                   "(the first at the usual port, the others at the next ports), so a program can give each its own work")
    p.add_argument("--max-computers", type=int, metavar="N", help="with --spread: at most this many other computers")
    p = add("use", "make sure a job has a server, stopping another server if the card is needed (prints its address)")
    p.add_argument("job", metavar="JOB", help="image, vision, text, video or music")
    p.add_argument("--keep-free", type=float, default=1.5, metavar="GB", help="as for start")
    p = add("ensure", "make sure these jobs have servers (starting what is not), side by side on different cards; print where each is")
    p.add_argument("kinds", nargs="+", metavar="JOB", help="jobs (image, vision, text, video, music; most important first), or a model name (that model is used for its job), or reason. What does not fit beside the others is reported as deferred, not started.")
    p.add_argument("--model-file", metavar="PATH", help="image or video: your own checkpoint instead of the catalog's")
    p.add_argument("--lora-dir", metavar="PATH", help="image or video: a folder of LoRAs")
    p.add_argument("--extra", metavar="OPTIONS", default="", help="image or video: more options for the model server (write --extra=--option)")
    p.add_argument("--lan", action="store_true", help="reachable from your network (there is no password)")
    p.add_argument("--cpu", action="store_true", help="do not use the graphics card")
    p.add_argument("--keep-free", type=float, default=1.5, metavar="GB", help="as for start")
    p.add_argument("--swap", action="store_true", help="stop a server nobody asked for if a card is needed (never one named here)")
    p = add("agent", "open the coding agent in a folder (this one, if none is given)")
    p.add_argument("folder", nargs="?", default=".")
    p.add_argument("--model", help="a text model; default: the recommended one you have")
    p.add_argument("--context", type=int, metavar="TOKENS", help="working memory for the model; default: 32768, or 65536 with --session")
    p.add_argument("--session", metavar="NAME", help="keep the model's working memory on disk under this name, and restore it")
    p.add_argument("--owner", metavar="APP", help="with --session: the program it belongs to")
    p = add("session", "saved working memory of text models (list | save | delete NAME)")
    p.add_argument("action", choices=["list", "save", "delete"])
    p.add_argument("names", nargs="*", metavar="NAME", help="delete: which sessions")
    p.add_argument("--owner", metavar="APP", help="list: only this program's; delete: all of this program's")
    p = add("path", "make 'workbench' work from any folder: on or off")
    p.add_argument("state", nargs="?", choices=["on", "off"])
    p = add("setup", "check what is needed; with --install, install it (Windows asks for permission)")
    p.add_argument("what", nargs="?", choices=["music", "image", "video"],
                   help="also check what compiling needs (image and video are compiled only for CUDA)")
    p.add_argument("--install", action="store_true", help="install what is missing")
    p = add("allow-lan", "let other computers on your private network reach the running server (asks for permission)")
    p.add_argument("--remove", action="store_true", help="remove the firewall rules this added")
    p = add("ram", "how much RAM a front end may use to keep models loaded: a number of GB, or auto")
    p.add_argument("gb", nargs="?")
    p = add("shared", "let a model that is too big for the card spill into RAM: on or off")
    p.add_argument("state", nargs="?", choices=["on", "off"])
    p = add("cards", "split text models across every graphics card (all), or use the largest (one)")
    p.add_argument("state", nargs="?", choices=["all", "one"])
    add("status", "what is running")
    p = add("stop", "stop what the workbench started")
    p.add_argument("kind", nargs="?", help="image, video, vision, text, reason or a program name")
    p.add_argument("--on", metavar="NODE", help="only on this other computer (its session): the one kind, or all of its servers and the claim when no kind is given")
    p.add_argument("--here", action="store_true", help="only this computer's servers (a session on another computer is left alone)")
    p = add("health", "graphics cards that dropped and servers that crashed here since the computer started")
    p.add_argument("--clear", action="store_true", help="forget them, and use a dropped card again")
    p = add("computers", "every computer the workbench can use: on or off, who holds it, which servers run where (nothing is changed)")
    p.add_argument("--cards", action="store_true", help="also each computer's graphics cards and fault flags (slower)")
    p = add("addon", "a Python environment another program asks for (add FILE | list | python NAME | remove NAME)")
    p.add_argument("action", choices=["add", "list", "python", "remove"])
    p.add_argument("target", nargs="?", metavar="FILE|NAME", help="add: the program's description file; python and remove: the add-on's name")
    p.add_argument("--yes", action="store_true", help="add: download and install (without this, only show what would be)")
    p.add_argument("--with", dest="groups", action="append", default=[], metavar="GROUP",
                   help="add: also fetch this group of the add-on's model files (may be repeated)")
    p = add("triggers", "find the words a LoRA reacts to (SD 1.5 and SDXL)")
    p.add_argument("paths", nargs="+", metavar="PATH", help="LoRA files or folders of them")
    p.add_argument("--images", "--image", "-image", "-images", action="store_true", help="also draw comparison pictures (SD 1.5 only)")
    p.add_argument("--model", help='with --images: "anime", or an SD 1.5 checkpoint file')
    p.add_argument("--strength", type=float, default=0.8, help="LoRA strength in the pictures")
    p.add_argument("--top", type=int, default=20, help="how many words to list (at most 100)")
    p.add_argument("--redo", action="store_true", help="in a folder run, do finished ones again")
    p.add_argument("--yes", action="store_true", help="download what is needed without asking")
    p.add_argument("--phrases", action="store_true", help="also combine the best words into phrases")
    p.add_argument("--ask", metavar="URL", help="with --phrases: the language model server (else a running text or vision server)")
    p.add_argument("--on", metavar="NAMES", help='share the scan between computers: Muster names with commas; "this" and "all" work too')
    p = add("download-all", "download every model and program, to keep or back up (without --yes: only show)")
    p.add_argument("models", nargs="*", metavar="MODEL", help="only these models or kinds (no programs then)")
    p.add_argument("--max-model", type=float, default=download_all.MAX_MODEL_GB, metavar="GB",
                   help=f"leave out larger models (default: {download_all.MAX_MODEL_GB}; 0: none left out)")
    p.add_argument("--no-programs", action="store_true", help="models only")
    p.add_argument("--yes", action="store_true", help="do it")
    p = add("compress", "keep downloaded models in compressed archives with recovery data, and delete idle copies (without --yes: only show)")
    p.add_argument("models", nargs="*", metavar="MODEL", help="only these models; their copies are deleted however recently used")
    p.add_argument("--days", type=int, help=f"delete copies not used for this long (default: the automatic setting, {packed.DAYS} unless changed)")
    p.add_argument("--keep", action="store_true", help="archive only; delete nothing")
    p.add_argument("--folder", metavar="PATH", help="where the archives are kept (move existing ones there yourself); '' for cache/packed")
    p.add_argument("--auto", metavar="on|off|DAYS", help="doing this by itself in the background: on, off, or after this many days unused")
    p.add_argument("--background", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--yes", action="store_true", help="do it")
    p.add_argument("--setup", action="store_true", help="only get what compressing needs (par2; on Linux, build the packer)")
    p = add("recall", "unpack a compressed model now, without starting it")
    p.add_argument("model")
    p = add("uninstall", "remove programs and models; keeps downloads and pictures")
    p.add_argument("--yes", action="store_true", help="do it (without this, only show what would be removed)")
    return top


def addon(args):
    if args.action == "list":
        found = addons.installed()
        return {"addons": found}, "\n".join(f"{a['name']:20} {a['title']}" for a in found) or "No add-ons."
    if not args.target:
        raise Problem("give the description file: workbench addon add FILE" if args.action == "add"
                      else f"give the add-on's name: workbench addon {args.action} NAME")
    if args.action == "python":
        python = str(addons.python_of(args.target))
        return {"name": args.target, "python": python}, python
    if args.action == "remove":
        addons.remove(args.target)
        return {"removed": args.target}, f"Removed {args.target}."
    if args.yes:
        done = addons.add(args.target, args.groups)
        return {**done, "done": True}, f"Installed {done['name']}. Its Python: {done['path']}"
    plan = addons.plan(args.target, args.groups)
    lines = [f"{plan['title']}: Python {plan['python']}, from {addons.INDEX}:", *(f"  {p}" for p in plan["packages"]),
             *([f"Model files from huggingface.co ({plan['download_bytes'] / 1e9:.1f} GB to download):"] if plan["files"] else []),
             *(f"  {f['bytes'] / 1e9:6.2f} GB  {f['to']}  ({f['repo']})" for f in plan["files"]),
             f"into {plan['folder']}",
             "It is installed like this already." if plan["current"] else
             "These are other people's programs. If you trust them, run again with --yes."]
    return {**plan, "done": False}, "\n".join(lines)


def session_command(args):
    if args.action == "save":
        held = [s for s in servers.running() if "session" in s]
        if not held:
            raise Problem("nothing running has a session. Start one with: workbench start MODEL --session NAME")
        tokens = servers.save_session(held[0])
        if tokens is None:
            raise Problem(f"session {held[0]['session']} was not saved.")
        return {"session": held[0]["session"], "tokens": tokens}, f"{held[0]['session']}: {tokens} tokens." if tokens else "There is nothing to save yet."
    if args.action == "delete":
        names = args.names or ([r["name"] for r in sessions.listed(args.owner)] if args.owner else [])
        if not names and not args.owner:
            raise Problem("give the session's name (workbench session list), or --owner APP.")
        for name in names:
            if args.owner and (sessions.read(name) or {}).get("owner") != args.owner:
                raise Problem(f"session {name} does not belong to {args.owner}.")
            servers.forget_session(name)
            sessions.delete(name)
        return {"deleted": names}, f"Deleted {', '.join(names)}." if names else "Nothing to delete."
    found = sessions.listed(args.owner)
    lines = [f"  {r['name']:24} {r['model']:20} {r.get('tokens', 0):>7} tokens {r.get('bytes', 0) / 1e9:6.2f} GB  "
             f"{r.get('saved', 'not saved yet')}  {r.get('owner') or ''}".rstrip() for r in found]
    return {"sessions": found}, "\n".join(lines) or "No sessions."


def run(args):
    """Returns (data for --json, text for people)."""
    if args.command == "addon":   # needs no catalog
        return addon(args)
    if args.command == "update":   # needs no catalog either: it must work when a catalog is what is broken
        if args.status:
            st = update.status()
            return {"status": st}, ("No update has been run here." if not st else
                                    (f"Updated to {st['commit'][:8]} ({st['branch']}) at {st['finished']}." if st.get("ok") else f"The last update failed: {st.get('error')}"))
        return update.update(branch=args.branch, repo=args.repo, only_check=args.check)
    if args.command == "health":   # needs no catalog: another computer asks this of us while a session is open
        if args.clear:
            health.clear()
        found = health.alerts()
        return {"boot": system.boot_time(), "alerts": found}, "\n".join(a["message"] for a in found) or "Nothing has gone wrong since this computer started."
    cat = catalog.load()
    if getattr(args, "model_file", None):   # before anything is claimed, copied or started
        modelfile.check(args.model_file)
    if args.command == "storage":
        if args.on:
            where = remote.target(args.on)
            remote.deploy(where)
            found = remote.run_there(where, ["storage"])
            moved, places = found["moved"], list(found["folders"].items())
        else:
            moved, places = storage.apply(cat), storage.where(cat)
        return {"moved": moved, "folders": dict(places)}, "\n".join(f"{name:24} {at}" for name, at in places) or "Nothing downloaded yet."
    if args.command == "errors":
        return {"codes": errors.CODES}, errors.table()
    if args.command == "list":
        hw = catalog.hardware()
        fit = catalog.fits(cat, hw["gpu_mb"], hw["ram_mb"], hw["text_gpu_mb"])
        models = [{"name": n, "installed": catalog.installed(cat, n), "fit": fit[n],
                   "compressed": any(catalog.packed(e) and not catalog.cached(e).is_file() for e in catalog.files(cat, n).values())} for n in cat["models"]]
        lines = [f"{m['name']:20} {m['fit']:12} {'installed' if m['installed'] else ''}{' (compressed)' if m['compressed'] else ''}" for m in models]
        programs = [{"name": n, "installed": apps.installed(cat, n)} for n in cat["apps"]]
        lines += [f"{a['name']:20} {'program':12} {'installed' if a['installed'] else ''}" for a in programs]
        return {"models": models, "programs": programs, "hardware": hw}, "\n".join([menu.hardware_line(hw), *lines])
    if args.command == "install":
        name = "text" if args.model == "reason" else args.model   # the service is a text model with a wrapper
        name = catalog.recommended(cat, name) if name in cat["kinds"] else name
        if name in cat["agents"]:
            agents.install_agent(cat, name)
        elif name in cat["apps"]:
            apps.install_app(cat, name)
        else:
            install.install(cat, name, args.own_model)
        return {"installed": name}, f"Installed {name}."
    if args.command == "start":
        server, already = servers.start(cat, args.model, lan=args.lan, cpu=args.cpu, keep_free=args.keep_free, file=args.file, extra=args.extra, use=args.use, session=args.session, owner=args.owner, context=args.context,
                                     model_file=args.model_file, lora_dir=args.lora_dir, card=args.card)
        note = " (was already running)" if already else ""
        if server["lan"]:
            note += f"\nOn your network: {server['lan_url']}"
            port = int(server["url"].rsplit(":", 1)[1])
            if system.manual_firewall(port):
                note += "\n" + system.manual_firewall(port)
            elif system.lan_allowed(port) is False:
                note += "\nThe firewall may be blocking other computers. To allow them: workbench allow-lan"
        return {**server, "already_running": already}, server["url"] + note
    if args.command == "answer":
        cluster.answer(args.id, args.value)
        return {"saved": True}, "Saved."
    if args.command == "where":
        found, note = ([cluster.here()], "") if args.here else cluster.machines()
        results, there = bench.load(), ({} if args.here else remote.running_there())
        ranked = cluster.options(cat, args.jobs, found, results, running={"this computer": servers.running(), **there}, swap=True)
        pick, question = cluster.choose(ranked, args.jobs)
        decision = cluster.assign(cat, args.jobs, found, results, None, servers.running(), there) if not question else {}
        wake = not pick["online"]
        shown = [{"node": o["node"], "online": o["online"], "local": o["local"], "concurrent": o["plan"]["concurrent"],
                  "placed": o["plan"]["placed"], "jobs": o["plan"]["jobs"], "needs_models_copied": o["needs_models_copied"],
                  "claimed_by": o.get("claimed_by"), "cards": [c["name"] for c in o["cards"]]} for o in ranked]
        parts = decision.get("parts") or []
        if len(parts) > 1:   # the jobs are split over several computers
            lines = ["Use: " + " and ".join(f"{p['node']} ({', '.join(p['jobs'])})" for p in parts)]
        else:
            lines = [f"Use: {(parts[0]['node'] if parts else pick['node'])}" + (" (switched off: Muster would wake it)" if wake else "")]
        lines += [f"  {o['node']}{'' if o['online'] else ' (off)'}{' (in use by ' + str(o['claimed_by']) + ')' if o['claimed_by'] and o['node'] not in there else ''}: "
                  + ("all at once" if o["concurrent"] else f"{o['placed']} of {len(args.jobs)} jobs, one at a time")
                  + " on " + ", ".join(o["cards"]) for o in shown]
        lines += ["  measured: " + w for w in decision.get("why", [])]
        if question:
            lines.append("Question: " + question["text"] + "\n  Answer with: " + question["answer_with"])
        if note:
            lines.append(note)
        return {"use": pick["node"], "parts": parts, "split": bool(decision.get("split")), "wake": wake, "options": shown, "question": question,
                "note": note, "measured": decision.get("why", [])}, "\n".join(lines)
    if args.command == "remote":
        if args.action == "start":
            if not args.jobs:
                raise Problem("give the jobs: workbench remote start image text")
            session = remote.start(cat, args.jobs, node=args.on, ttl=int(args.hours * 3600), model_file=args.model_file,
                                   lora_dir=args.lora_dir, extra=args.extra)
            if not os.environ.get("WORKBENCH_NO_MEASURE"):
                remote.measure_new([{**x, "node": session["node"]} for x in session["servers"]])
            lines = [f"{x['job']}: {x['url']}  (running on {session['node']}: {', '.join(x.get('card_names') or [])})" for x in session["servers"]]
            lines += [f"{w['job']}: {w['action']}, {w['reason']}" for w in session.get("waiting", [])]
            return session, "\n".join(lines)
        if args.action == "status":
            session = remote.status()
            if not session:
                return {"session": None}, "No remote session."
            lines = []
            for one in session["sessions"]:
                lines.append(f"On {one['node']} for: {', '.join(one['jobs'])}; claim ends in {one['claim_ends_in_s'] // 60} min")
                lines += [f"  {x['job']}: {x['url']}" + ("" if one["tunnels_alive"].get(x["url"].rsplit(":", 1)[1]) else "  (TUNNEL DOWN)") for x in one["servers"]]
                if not one["keepalive_alive"]:
                    lines.append("  the claim is no longer being renewed")
            return {"session": session}, "\n".join(lines)
        done = remote.stop(node=args.on)
        return {"stopped": done is not None, "session": done}, f"Stopped the session on {done['node']}." if done else "No remote session."
    if args.command == "tune":
        if args.on:
            done = tune.on(cat, args.on, args, remote, cluster, sync)
            return done, done.get("text") or json.dumps(done, indent=2)
        if args.build:
            tune.stage(cat, args.build)
        if args.use:
            tune.use(cat, args.use)
            return {"using": args.use}, f"Image servers here now use the {args.use} build (from their next start)."
        rows = tune.compare(cat, model=args.model, model_file=args.model_file, card=args.card, options=args.tries)
        current = catalog.backend("image") or "usual"
        text = tune.lines(rows, current)
        return {"results": rows, "using": current, "text": text}, text
    if args.command == "bench":
        every = system.graphics_cards()
        cards = [args.card] if args.card is not None else range(len(every))
        if args.card is not None and not 0 <= args.card < len(every):
            raise Problem(f"there is no card {args.card} (see: workbench cards).")
        jobs = args.jobs or [j for j in bench.UNITS if any(catalog.installed(cat, n) for n in catalog.of_kind(cat, j))]
        held = {c for s in servers.running() for c in s.get("cards", [])}
        done, skipped = [], []
        for card in cards:
            if card in held:
                skipped.append({"card": card, "why": "in use by a server; stop it first"})
                continue
            for job in jobs:
                model, score = bench.run(cat, job, card)
                done.append({"card": card, "name": every[card][0], "job": job, "model": model, "score": round(score, 2), "unit": bench.UNITS[job]})
        lines = [f"{d['name']} (card {d['card']}): {d['job']} {d['score']} {d['unit']} with {d['model']}" for d in done]
        lines += [f"card {x['card']}: skipped, {x['why']}" for x in skipped]
        return {"results": done, "skipped": skipped}, "\n".join(lines) or "Nothing to measure: no model is installed."
    if args.command == "get":
        jobs, pins, others = plan.split(cat, args.names)
        if remote.sessions() and (others or not jobs):   # computers are open for the workbench's jobs; a program such as koboldcpp is not one of them
            raise Problem(f"{(others or ['that'])[0]} cannot run on another machine yet: use jobs ({', '.join(plan.JOBS)}) or model names.")
        if args.spread:
            if len(jobs) != 1 or others or args.local:
                raise Problem("--spread takes exactly one job and not --local, for example: workbench get image --spread")
            return pool.get(cat, args, jobs, args.names, pins, run)
        if jobs and not args.local:
            found, _ = cluster.machines()
            decision = cluster.assign(cat, jobs, found, bench.load(), pins, servers.running(), remote.running_there())
            if decision.get("question"):
                question = decision["question"]
                raise Problem(question["text"] + f"\n  Answer with: {question['answer_with']}  then try again.")
            if decision.get("parts"):
                for line in decision["why"]:
                    say("Choosing with: " + line)
                done = remote.run_parts(cat, decision["parts"], pins, keep_free=args.keep_free, model_file=args.model_file,
                                        lora_dir=args.lora_dir, extra=args.extra)
                return {**done, "split": decision["split"]}, "\n".join(f"{x['job']}: {x['url']}  (on {x['node']})" for x in done["servers"])
        args.command, args.kinds, args.swap, args.lan, args.cpu, args.strict = "ensure", args.names, True, False, False, True   # here
    if args.command in ("plan", "use", "ensure"):
        names = [args.job] if args.command == "use" else args.jobs if args.command == "plan" else args.kinds
        jobs, pins, others = plan.split(cat, names)
        if args.command in ("plan", "use") and others:
            raise Problem(f"{others[0]} is not a job or a model: jobs are {', '.join(plan.JOBS)}.")
        mine = {"lan": args.lan, "cpu": args.cpu} if args.command == "ensure" else {}
        swap = args.command == "use" or getattr(args, "swap", False)
        every = system.graphics_cards()
        results = bench.load()
        own_file = args.command == "ensure" and bool(args.model_file)     # a model named by the caller then needs no file of its own
        chosen = plan.plan(jobs, [{**c, "speed": bench.speeds(c["name"], results)} for c in health.cards()], servers.running(),
                           plan.models_from(cat, lambda n: catalog.installed(cat, n, own_file and n in pins.values()), system.ram_mb()),
                           swap=swap, pins=pins) if jobs else \
            {"mode": "parallel", "concurrent": True, "jobs": [], "stop": []}
        if getattr(args, "strict", False):   # `get`: a program is waiting for this, so "cannot" is an error, not an empty answer
            bad = next((j for j in chosen["jobs"] if j["action"] == "impossible"), None)
            if bad:
                code, message, facts = plan.explain(cat, bad["job"], health.cards(), system.ram_mb(), pins.get(bad["job"]))
                raise Problem(message, code=code, **facts)
        if args.command == "plan":
            lines = [f"{j['job']}: " + (f"{j['action']} {j['model']} on {', '.join(every[i][0] for i in j['cards']) or 'no card'}" if "model" in j else f"{j['action']}: {j['reason']}") for j in chosen["jobs"]]
            lines += [f"would stop {x['model']}" for x in chosen["stop"]]
            lines.append("These can run at the same time." if chosen["concurrent"] else "Not everything can run at the same time: one job at a time.")
            return chosen, "\n".join(lines)
        if args.command == "use":
            job = chosen["jobs"][0]
            if job["action"] in ("deferred", "impossible"):
                raise Problem(f"{args.job}: {job['reason']}")
        # Everything asked for, or nothing new: a failure stops the ones this call started, not the ones that were already there.
        got, started = [], []
        try:
            for x in chosen["stop"]:
                servers.stop(x["kind"])
            for j in chosen["jobs"]:
                if j["action"] == "reuse":
                    wanted = Path(args.model_file).expanduser().resolve() if args.command == "ensure" and args.model_file else None
                    if wanted and j["kind"] in ("image", "video") and str(wanted) != next(
                            (x.get("model_file") for x in servers.running() if x["kind"] == j["kind"]), None):
                        # a different checkpoint was asked for: that cannot be loaded into the running server
                        servers.stop(j["kind"])
                        server, already = servers.start(cat, j["model"], keep_free=args.keep_free, model_file=args.model_file,
                                                        lora_dir=args.lora_dir, extra=args.extra, **mine)
                    else:
                        server, already = servers.start(cat, j["kind"])
                elif j["action"] == "start":
                    own = {"model_file": args.model_file, "lora_dir": args.lora_dir, "extra": args.extra} \
                        if args.command == "ensure" and j["kind"] in ("image", "video") else {}
                    server, already = servers.start(cat, j["model"], keep_free=args.keep_free, card=j["cards"][0], **mine, **own)
                else:
                    continue
                got.append({**server, "job": j["job"], "already_running": already})
                if not already:
                    started.append(server["kind"])
            if args.command == "ensure":
                for kind in others:
                    server, already = servers.start(cat, kind, keep_free=args.keep_free, **mine)
                    got.append({**server, "job": kind, "already_running": already})
                    if not already:
                        started.append(server["kind"])
        except Problem:
            for kind in started:
                servers.stop(kind)
            raise
        waiting = [j for j in chosen["jobs"] if j["action"] in ("deferred", "impossible")]
        text = [f"{x['job']}: {x['url']}" + (" (was already running)" if x["already_running"] else "") for x in got]
        text += [f"{j['job']}: {j['action']}, {j['reason']}" for j in waiting]
        return {"servers": got, "mode": chosen["mode"], "concurrent": chosen["concurrent"], "waiting": waiting}, "\n".join(text)
    if args.command == "session":
        return session_command(args)
    if args.command == "agent":
        server = agents.open_in(cat, next(iter(cat["agents"])), args.folder, args.model, args.context, args.session, args.owner)
        return server, f"Opened, using {server['model']}. When you are done: workbench stop"
    if args.command == "path":
        if args.state:
            system.set_on_path(args.state == "on")
        state = system.on_path()
        text = f"The 'workbench' command from any folder: {'on' if state else 'off'}."
        if args.state:
            text += " Open a new terminal to see the change."
        return {"on_path": state}, text
    if args.command == "setup":
        def check():
            found = system.missing_requirements()
            compiled = args.what == "music" or (args.what in ("image", "video") and system.build_backend() == "cuda")
            return found + (system.missing_build_tools() if compiled else [])
        if args.install:
            for _, package in check():
                if package:
                    system.install_package(package)
        left = [what for what, _ in check()]
        if args.install and left:
            raise Problem("still missing: " + "; ".join(left))
        return {"missing": left}, "Missing: " + "; ".join(left) if left else "Everything needed is present."
    if args.command == "allow-lan":
        if args.remove:
            if not system.remove_lan_rules():
                raise Problem("the rules were not removed.")
            return {"removed": True}, "Firewall rules removed."
        lan = [x for x in servers.running() if x["lan"]]
        if not lan:
            raise Problem("start a server with --lan first, then run this.")
        for server in lan:
            port = int(server["url"].rsplit(":", 1)[1])
            if system.manual_firewall(port):
                return {"lan_url": server["lan_url"], "manual": system.manual_firewall(port)}, system.manual_firewall(port)
            if not system.allow_lan(port):
                raise Problem("the firewall was not changed.")
        return {"lan_url": lan[0]["lan_url"], "lan_urls": [x["lan_url"] for x in lan]}, "Other computers can use " + ", ".join(x["lan_url"] for x in lan)
    if args.command == "ram":
        total = ram.total_gb()
        if args.gb == "auto":
            ram.choose(None)
        elif args.gb:
            if not args.gb.isdigit():
                raise Problem("give a whole number of GB, or auto.")
            ram.choose(ram.check(int(args.gb), total))
        now = ram.chosen()
        text = "not chosen yet" if now is ram.UNSET else "the front end decides" if now is None else f"{now} GB"
        options = [{"gb": gb, "description": d} for gb, d in ram.presets(total)]
        lines = [f"{total} GB of RAM. For keeping models loaded: {text}"]
        lines += [f"  {'auto' if o['gb'] is None else o['gb']:<5} {o['description']}" for o in options]
        return {"total_gb": total, "chosen_gb": None if now is ram.UNSET else now, "options": options}, "\n".join(lines)
    if args.command == "shared":
        if args.state:
            ram.set_shared(args.state == "on")
        return {"shared_graphics_memory": ram.shared()}, f"Shared graphics memory: {'on' if ram.shared() else 'off'}. {ram.SHARED_NOTE}"
    if args.command == "cards":
        if args.state:
            ram.set_all_cards(args.state == "all")
        every = system.graphics_cards()
        using = "all of them" if ram.all_cards() else "the largest one"
        held = servers.running()
        listed = [{"card": i, "name": n, "memory_mb": mb,
                   "used_by": next((x["model"] for x in held if i in x.get("cards", [])), None)} for i, (n, mb) in enumerate(every)]
        lines = [f"  {c['card']}: {c['name']}, {c['memory_mb']} MB" + (f", used by {c['used_by']}" if c["used_by"] else ", free") for c in listed]
        return ({"all_graphics_cards": ram.all_cards(), "cards_found": len(every), "cards": listed},
                "\n".join([f"Text models use {using} ({len(every)} graphics card(s) found).", *lines]))
    if args.command == "status":
        current = servers.running()
        text = "\n".join(f"{s['model']}{' (' + s['backend_model'] + ')' if 'backend_model' in s else ''} at {s['url']}"
                         + (f" on {', '.join(s['card_names'])}" if s.get("card_names") else "") for s in current) or "Nothing is running."
        note = "" if current or not watch.NOTE.exists() else watch.NOTE.read_text(encoding="utf-8")
        session = remote.status()
        if session:
            text = (text + "\n" if current else "") + f"On {session['node']}: " + ", ".join(f"{x.get('job', x.get('kind'))} at {x['url']}" for x in session["servers"])
        found = computers.alerts()
        note = "\n".join([note, *(f"ALERT {a['node']}: {a['message']}" for a in found)]).strip()
        return {"running": current, "remote": session, "stopped_because": "" if current or not watch.NOTE.exists() else watch.NOTE.read_text(encoding="utf-8"),
                "alerts": found}, f"{text}\n{note}".rstrip()
    if args.command == "computers":
        data = computers.overview(with_cards=args.cards)
        return data, computers.lines(data)
    if args.command == "stop" and args.on:   # one other computer; this computer's servers stay
        if not remote.load(args.on):
            raise Problem(f"there is no session on {args.on}.")
        if args.kind:
            remote.stop_kind(args.kind, node=args.on)
        else:
            remote.stop(node=args.on)
        return {"stopped": [args.on + (f" ({args.kind})" if args.kind else "")]}, f"Stopped {args.on}{' ' + args.kind if args.kind else ''}."
    if args.command == "stop" and args.here:
        stopped = [s["model"] for s in servers.stop(args.kind)]
        return {"stopped": stopped}, f"Stopped {', '.join(stopped)}." if stopped else "Nothing was running here."
    if args.command == "stop":
        session = remote.load()
        if session and args.kind:   # one kind of server on the other machine
            remote.stop_kind(args.kind)
        elif session:
            remote.stop()
        stopped = [s["model"] for s in servers.stop(args.kind)]
        if session:
            stopped = [f"{session['node']}" + (f" ({args.kind})" if args.kind else "")] + stopped
        return {"stopped": stopped}, f"Stopped {', '.join(stopped)}." if stopped else "Nothing was running."
    if args.command == "compress":
        if args.setup:
            done = packed.setup()
            return {"installed": done}, f"Set up: {', '.join(done)}." if done else "Nothing to set up."
        if args.background:
            system.lower_priority()
            packed.auto(cat, servers.running)
            return {}, ""
        if args.folder is not None:
            packed.configure(folder=str(Path(args.folder).expanduser().resolve()) if args.folder else "")
            if not args.auto and not args.yes and not args.models:
                return {"folder": str(packed.folder())}, f"Archives are kept in {packed.folder()}."
        if args.auto:
            if args.auto not in ("on", "off") and not (args.auto.isdigit() and int(args.auto) > 0):
                raise Problem("--auto takes on, off, or a number of days.")
            packed.configure(**({"auto": args.auto == "on"} if not args.auto.isdigit() else {"auto": True, "days": int(args.auto)}), ran=0)
            now = packed.settings()
            text = f"Archiving by itself: {'on, after ' + str(now['days']) + ' days unused' if now['auto'] else 'off'}."
            return {"auto": now["auto"], "days": now["days"]}, text
        days = packed.settings()["days"] if args.days is None else args.days
        for name in args.models:
            if not addons.record_of(name):
                catalog.model(cat, name)
        adding = packed.unarchived(cat, args.models)
        sizes = {name: sum(f.stat().st_size for f in found) for name, found in adding.items()}
        lines = [f"  {name}: {len(adding[name])} file(s), {sizes[name] / 1e9:.1f} GB to archive" for name in adding]
        failed, deleted = [], []
        if args.yes:
            for number, (name, found) in enumerate(adding.items(), 1):
                say(f"[{number} of {len(adding)}] {name}: {sizes[name] / 1e9:.1f} GB")
                try:
                    packed.add(name, found)
                except (Problem, OSError) as error:   # the others are still worth doing
                    say(f"NOTE: {name} was not archived: {error}")
                    failed.append(name)
        found, skipped = packed.candidates(cat, servers.running(), days, args.models)
        if not args.keep:
            if args.yes:
                for row in found:
                    freed = packed.delete(cat, row, servers.running)
                    if freed:
                        deleted.append(row["file"])
                        lines.append(f"  {row['file']}: deleted from the cache, {freed / 1e9:.1f} GB freed")
            else:
                lines += [f"  {r['file']}  {r['bytes'] / 1e9:.1f} GB: unused {r['days_unused']} day(s), would be deleted once archived" for r in found]
        if args.models and not args.keep:
            lines += [f"  {r['file']}: kept in the cache, {r['why']}" for r in skipped]
        elif skipped and not args.keep:
            lines.append(f"  ({len(skipped)} file(s) stay in the cache: recently used, in use, linked from elsewhere, or too large to archive)")
        if not args.yes and lines:
            lines.append(f"Archives go in {packed.folder()}, each with {packed.RECOVERY}% recovery data. Run again with --yes to do it.")
        return ({"folder": str(packed.folder()), "to_archive": sizes, "failed": failed, "deleted": deleted,
                 "skipped": skipped, "done": args.yes}, "\n".join(lines) or "Nothing to do.")
    if args.command == "recall":
        if args.model not in cat["models"] and addons.record_of(args.model):
            addons.recall(args.model)
            return {"recalled": args.model}, f"{args.model} is ready."
        if not catalog.installed(cat, args.model):
            raise Problem(f"{args.model} is not installed. Run: workbench install {args.model}")
        packed.ready(cat, args.model)
        return {"recalled": args.model}, f"{args.model} is ready."
    if args.command == "triggers":
        return triggers.run(args.paths, args.images, args.model, args.strength, args.top, args.redo, args.yes, args.json,
                            args.phrases, args.ask, args.on)
    if args.command == "download-all":
        return download_all.run(cat, args.models, args.max_model, not args.no_programs, args.yes)
    if args.command == "uninstall":
        if servers.running():
            raise Problem("a server is running. Run: workbench stop")
        doomed, only_copy = install.uninstall_plan(cat)
        removal = {"remove": [str(p) for p in doomed], "move_to_cache_first": [str(p) for p in only_copy]}
        listed = "\n".join(f"  {p}" for p in removal["remove"]) or "  nothing"
        if args.yes:
            install.uninstall(cat)
            return {**removal, "done": True}, f"Removed:\n{listed}"
        return {**removal, "done": False}, f"Would remove:\n{listed}\nRun again with --yes to do it."


def main():
    args = parser().parse_args()
    if args.command is None:
        packed.trigger()
        return menu.main()
    try:
        data, text = run(args)
    except Problem as problem:
        if args.json:
            print(json.dumps({"ok": False, "error": str(problem).strip(), **({"code": problem.code, **problem.info} if problem.code else {})}))
        say(str(problem))
        return 1
    except KeyboardInterrupt:
        return 130
    print(json.dumps({"ok": True, **data}, indent=2) if args.json else text)
    if args.command in ("start", "ensure", "get", "use", "stop", "triggers"):   # "get" turns into "ensure" on the way
        packed.trigger()
    return 0


if __name__ == "__main__":   # tests import this module
    sys.exit(main())
