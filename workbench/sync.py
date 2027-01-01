"""Copy your own model files (a checkpoint, a folder of LoRAs) to the machine that will use them, once.
A file is kept there by the hash of its contents (checkpoints) or by its name and hash (LoRAs, which a program
refers to by name), so a file that is already there is never sent again, and a changed file is."""
import hashlib
import json
import subprocess
import tempfile
import time
from pathlib import Path

from .common import CACHE, Problem, say

HASHES = CACHE / "file-hashes.json"          # (path, size, modified) -> sha256, so a big file is read once
BASE = "GenerativeWorkbench"            # the workbench on the machine, from its home folder (or a full path: remote.folder)
MODELS_THERE = "cache/user-models"
LORAS_THERE = "cache/user-loras"
LORA_TYPES = (".safetensors", ".ckpt", ".pt", ".gguf")
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
BLOCK = 1024 * 1024
EVERY = 2.0             # seconds between the lines that say how far a copy is


def quote(text):
    """For the shell on the other machine: a file name may hold spaces, brackets or an apostrophe."""
    return "'" + text.replace("'", "'\\''") + "'"


def sha256(path):
    path = Path(path)
    stat = path.stat()
    key = f"{path.resolve()}|{stat.st_size}|{stat.st_mtime_ns}"
    try:
        known = json.loads(HASHES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = {}
    if key in known:
        return known[key]
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            digest.update(block)
    known[key] = digest.hexdigest()
    HASHES.parent.mkdir(parents=True, exist_ok=True)
    HASHES.write_text(json.dumps(known), encoding="utf-8")
    return known[key]


def _at(path):
    """A path as the other machine's shell is given it: from the home folder, or as it is when it is a full path."""
    return quote(path) if path.startswith("/") else f"~/{quote(path)}"


def _there(ssh, where, command):
    code, out = ssh(where, command)
    return code, out.strip()


def send(where, local, folder_there, name, digest, ssh, copy):
    """Make sure the machine has this file as <folder>/<name> with this hash. Returns True if it had to be sent.
    ssh(where, command) -> (code, output); copy(local, where, remote_path) sends one file."""
    remote = f"{folder_there}/{name}"
    code, out = _there(ssh, where, f"cd ~ && [ -f {quote(remote)} ] && sha256sum {quote(remote)} | cut -d' ' -f1")
    if code == 0 and out == digest:
        return False
    say(f"Sending {name} ({Path(local).stat().st_size / 2**30:.1f} GB) ...")
    code, out = _there(ssh, where, f"mkdir -p {_at(folder_there)}")
    if code:
        raise Problem(f"could not make the folder on {where}: {out}")
    copy(local, where, f"{folder_there}/{name}.part")
    part = quote(remote + ".part")
    code, out = _there(ssh, where, f"cd ~ && sha256sum {part} | cut -d' ' -f1")
    if code or out != digest:
        _there(ssh, where, f"rm -f {_at(remote + '.part')}")
        raise Problem(f"{name} arrived damaged on {where} (it was not kept). Try again.")
    _there(ssh, where, f"cd ~ && mv -f {part} {quote(remote)}")
    return True


def stream(local, where, remote):
    """Copy one file through ssh, saying every few seconds how far it is (scp says nothing when nobody is watching a terminal).
    remote: the path there, from the home folder."""
    local = Path(local)
    name = local.name.removesuffix(".part")
    total, done, said = local.stat().st_size, 0, time.monotonic()
    with tempfile.TemporaryFile() as errors, open(local, "rb") as f:
        proc = subprocess.Popen([*SSH, where, f"cat > {quote(remote)}"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors)
        try:
            for block in iter(lambda: f.read(BLOCK), b""):
                proc.stdin.write(block)
                done += len(block)
                if time.monotonic() - said >= EVERY and done < total:
                    said = time.monotonic()
                    say(f"Sending {name}: {done * 100 // total}% ({done / 2**30:.1f} of {total / 2**30:.1f} GB)")
            proc.stdin.close()
        except OSError:         # ssh went away; what it said is read below
            pass
        except BaseException:
            proc.kill()
            raise
        if proc.wait() or done < total:
            errors.seek(0)
            why = errors.read().decode("utf-8", "replace").strip().splitlines()
            raise Problem(f"could not copy {name} to {where}" + (f": {why[-1]}" if why else "."))
    say(f"Sending {name}: 100% ({total / 2**30:.1f} of {total / 2**30:.1f} GB)")


def model_file(where, local, ssh, copy=stream, base=BASE):
    """A checkpoint. Returns its absolute path on the machine."""
    local = Path(local)
    digest = sha256(local)
    folder = f"{base}/{MODELS_THERE}/{digest}"
    send(where, local, folder, local.name, digest, ssh, copy)
    return f"{_full(ssh, where, folder)}/{local.name}"


def _full(ssh, where, folder):
    """The absolute path on the machine of a folder given from its home folder."""
    if folder.startswith("/"):
        return folder
    code, home = _there(ssh, where, "echo $HOME")
    return f"{home}/{folder}"


def lora_folder(where, local, ssh, copy=stream, base=BASE):
    """Every LoRA file directly in the folder, by name. Returns the folder's absolute path on the machine and how many were sent."""
    local, sent, folder = Path(local), 0, f"{base}/{LORAS_THERE}"
    _there(ssh, where, f"mkdir -p {_at(folder)}")   # even with nothing to send: the server is given this folder
    for path in sorted(p for p in local.iterdir() if p.is_file() and p.suffix.lower() in LORA_TYPES):
        sent += send(where, path, folder, path.name, sha256(path), ssh, copy)
    return _full(ssh, where, folder), sent
