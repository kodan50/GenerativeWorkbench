"""An image server on another computer, for the trigger test pictures (ModelScanner/triggerscan/check_words.py).

The computer is already claimed by the split scan (triggerfarm.py). While its server runs it is listed as a
remote session, so that `workbench remote stop` cleans up after a run that was ended from outside. A computer
that has a session or an image server already is left alone.
"""
import contextlib
import threading
import time
from pathlib import Path

from . import catalog, remote, sync, triggerfarm
from .common import Problem

MODEL = "sd15"
LOCK = threading.Lock()   # the sessions file and the choice of a port here, shared by every computer's thread


@contextlib.contextmanager
def server(node, checkpoint, lora_dir):
    """The address here of an image server on `node` with this checkpoint and LoRA folder; stopped on the way out."""
    if node in remote.sessions():
        raise Problem(f"{node} has an open session, which is left alone (workbench remote stop --on {node}).")
    where = remote.target(node)
    cat = catalog.load()
    if any(s["kind"] == "image" for s in remote.run_there(where, ["status"])["running"]):
        raise Problem(f"{node} already has an image server running.")
    remote.prepare(cat, where, {"model": MODEL}, {"image": MODEL}, str(checkpoint))
    own = ["--model-file", sync.model_file(where, Path(checkpoint).resolve(), remote.ssh, base=remote.folder(where)),
           "--lora-dir", sync.lora_folder(where, lora_dir, remote.ssh, base=remote.folder(where))[0]]
    session = {"node": node, "jobs": ["image"], "ttl_s": triggerfarm.TTL, "claimed_at": int(time.time()), "woke": False,
               "servers": [], "tunnels": [], "keepalive": None, "target": where, "made_by": "triggers"}
    with LOCK:
        remote._save(session)   # first, so that an interrupted start can still be undone
    try:
        url = remote.run_there(where, ["start", MODEL, *own])["url"].rstrip("/")
        with LOCK:
            port = int(url.rsplit(":", 1)[1])
            tunnel = remote.open_tunnel(where, port, local=remote._local_port(cat, port, True))
            url = f"{url.rsplit(':', 1)[0]}:{tunnel['port']}"
            session["tunnels"].append(tunnel)
            session["servers"] = [{"kind": "image", "job": "image", "url": url}]
            remote._save(session)
        yield url
    finally:
        with LOCK:
            remote.stop(node=node, quiet=True)
