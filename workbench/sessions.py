"""Sessions: a text model's working memory kept on disk under a name, so that after a restart it does not
read everything again. Opt in with --session NAME. A session holds what the model read, not the chat
itself (the program keeps that), so deleting one only costs reading time. It is kept until deleted."""
import hashlib
import json
import os
import re
import shutil
import time
import urllib.request

from . import catalog
from .common import CACHE, Problem, say

FOLDER = CACHE / "sessions"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
MEMORY, RECORD = "memory.bin", "session.json"


def folder(name):
    if not NAME.fullmatch(name or ""):
        raise Problem("a session name is 1 to 64 letters, digits, '.', '_' or '-', starting with a letter or digit.")
    return FOLDER / name


def read(name):
    """Its record, or None if there is no such session."""
    try:
        return json.loads((folder(name) / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write(name, record):
    temp = folder(name) / (RECORD + ".tmp")
    temp.write_text(json.dumps(record, indent=2), encoding="utf-8")
    temp.replace(folder(name) / RECORD)


def _fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def prepare(cat, name, model, context, owner=None):
    """Before the server starts. Makes the session, or checks that it can be used with this model.
    Returns (record, whether there is saved memory to restore)."""
    record = read(name)
    wanted = {"model_files": _fingerprint(sorted(e["sha256"] for e in catalog.files(cat, model).values())),
              "program": _fingerprint(cat["kinds"]["text"]["program"])}
    if record is None:
        record = {"name": name, "owner": owner, "model": model, "created": time.strftime("%Y-%m-%d %H:%M:%S"), **wanted}
    if record["model"] != model:
        raise Problem(f"session {name} was made with {record['model']}. Use that model, another name, or: workbench session delete {name}")
    if owner and record.get("owner") != owner:
        raise Problem(f"session {name} belongs to {record.get('owner') or 'no program'}, not {owner}.")
    memory = folder(name) / MEMORY
    stale = memory.exists() and any(record.get(k) != v for k, v in wanted.items())
    if memory.exists() and not stale and context and record.get("tokens", 0) > context:
        raise Problem(f"session {name} holds {record['tokens']} tokens, more than this working memory of {context}. "
                      f"Start it with --context {record['tokens']} or more.")
    folder(name).mkdir(parents=True, exist_ok=True)
    if stale:
        say(f"NOTE: the model or llama.cpp changed since session {name} was saved, so it starts from nothing.")
        memory.unlink()
        record = {k: v for k, v in record.items() if k not in ("tokens", "bytes", "saved")}
    record.update(wanted)
    _write(name, record)
    return record, memory.exists()


def options(name):
    """What llama.cpp's server needs to save and restore there."""
    return ["--slot-save-path", str(folder(name)) + os.sep]


def _slot(url, action, filename):
    request = urllib.request.Request(f"{url}/slots/0?action={action}", json.dumps({"filename": filename}).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=300) as reply:
        return json.load(reply)


def restore(url, name):
    """Load the saved memory into the running server. Returns how many tokens, or 0 if it could not."""
    try:
        return _slot(url, "restore", MEMORY)["n_restored"]
    except (OSError, ValueError, KeyError) as error:
        say(f"NOTE: session {name} could not be restored ({error}). The model reads from the start, "
            "and stopping will replace what was saved.")
        return 0


def save(server):
    """Write the running server's memory to its session. Returns how many tokens were saved (0: nothing to save)."""
    name = server["session"]
    record = read(name)
    if record is None:   # deleted while the server ran
        return 0
    new = folder(name) / (MEMORY + ".new")
    try:
        tokens = _slot(server["url"], "save", new.name)["n_saved"]
        if tokens:   # an idle server has nothing, which must not replace what an earlier run saved
            new.replace(folder(name) / MEMORY)
            record.update(tokens=tokens, bytes=(folder(name) / MEMORY).stat().st_size,
                          context=server.get("context"), saved=time.strftime("%Y-%m-%d %H:%M:%S"))
            _write(name, record)
        return tokens
    finally:
        new.unlink(missing_ok=True)


def listed(owner=None):
    found = [read(p.name) for p in sorted(FOLDER.glob("*")) if p.is_dir() and NAME.fullmatch(p.name)]
    return [r for r in found if r and (owner is None or r.get("owner") == owner)]


def delete(name):
    if not folder(name).is_dir():
        raise Problem(f"there is no session {name}.")
    shutil.rmtree(folder(name))
