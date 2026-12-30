"""Runs beside a server. Stops it before the computer runs out of RAM, or when it has lost its graphics card, and records
a lost card or a crash (health.py).

Started by servers.py as:  python -m workbench.watch <process id> <started at> <GB to keep free> [<log> <server as JSON>]
It ends by itself when the server does.

It looks at the RAM that is actually free. A limit on what the server may reserve does not work:
on Windows, programs reserve many times more than they use.
"""
import json
import sys
import time

from . import health, system
from .common import CACHE

NOTE = CACHE / "stopped-by-watch.txt"   # why a server was stopped, for whoever asks next


def _lost(log, seen):
    """The line saying the card is gone, if the log has gained one. seen: [bytes read so far, the end of what was read]."""
    try:
        with open(log, "rb") as f:
            f.seek(seen[0])
            more = f.read()
    except OSError:
        return ""
    text = seen[1] + more
    seen[0], seen[1] = seen[0] + len(more), text[-200:]
    found = health.LOST.search(text)
    if not found:
        return ""
    return text[text.rfind(b"\n", 0, found.start()) + 1:].split(b"\n")[0].decode("utf-8", "replace").strip()


def _card_lost(server, line):
    incident = health.record("card_lost", server, line)
    NOTE.parent.mkdir(parents=True, exist_ok=True)
    NOTE.write_text(health.message(incident, incident["marked"]), encoding="utf-8")


def watch(pid, started_at, keep_free_mb, pause=0.5, log=None, server=None):
    """Returns True if it had to stop the server."""
    seen = [0, b""]
    while system.process_started_at(pid) == started_at:
        line = _lost(log, seen) if log else ""
        if line:           # it stays up after losing the card, but everything asked of it then fails
            _card_lost(server, line)
            system.kill(pid)
            return True
        free = system.ram_free_mb()
        if free < keep_free_mb:
            if server:
                health.expect_stop(pid, started_at)
            system.kill(pid)
            NOTE.parent.mkdir(parents=True, exist_ok=True)
            NOTE.write_text(f"The server was stopped because only {free / 1024:.1f} GB of RAM was free "
                            f"(it keeps {keep_free_mb / 1024:.1f} GB free). Try a smaller model, close other "
                            "programs, or start it with --keep-free 0.", encoding="utf-8")
            return True
        time.sleep(pause)
    if server and not health.was_expected(pid, started_at):   # it ended without the workbench stopping it
        line = _lost(log, seen) if log else ""
        if line:
            _card_lost(server, line)
        else:
            health.record("crashed", server)
    return False


if __name__ == "__main__":
    watch(int(sys.argv[1]), int(sys.argv[2]), int(float(sys.argv[3]) * 1024),
          log=sys.argv[4] if len(sys.argv) > 4 else None, server=json.loads(sys.argv[5]) if len(sys.argv) > 5 else None)
