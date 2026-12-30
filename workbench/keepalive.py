"""Keeps the claim of a remote session alive.  Started by remote.py as:  python -m workbench.keepalive <node> <ttl seconds>
Renews a third of the way through the claim. Ends when the session is gone, or the claim can no longer be renewed
(someone else has the machine, or it ran out): then it notes why, and `workbench remote status` shows it."""
import sys
import time

from . import cluster, fleet, remote
from .common import CACHE

NOTE = CACHE / "keepalive-note.txt"


def renew_once(node, ttl, call=cluster.call):
    """True if the claim was renewed."""
    answer = call("renew", node, "-t", str(ttl), allow_failure=True)
    return bool(answer.get("ok"))


def loop(node, ttl, pause=None, call=cluster.call, sleep=time.sleep, session=remote.load, tick=30, clock=time.monotonic,
         repair=remote.repair_tunnels, check=None):
    """Every `tick` seconds: reopen a tunnel that died; every third of the claim time: renew the claim."""
    pause = pause or max(30, ttl // 3)
    due = clock() + pause
    while True:
        sleep(min(tick, pause))
        current = session(node)
        if not current or current["node"] != node:
            return "session ended"
        try:
            repair(node=node)
        except Exception as error:   # a failed repair must not stop the renewals
            NOTE.parent.mkdir(parents=True, exist_ok=True)
            NOTE.write_text(f"A tunnel could not be repaired: {error}", encoding="utf-8")
        if check and current.get("target"):
            try:
                check(node, current["target"])      # a dropped card or a frozen computer is noticed here
            except Exception as error:
                NOTE.parent.mkdir(parents=True, exist_ok=True)
                NOTE.write_text(f"The computer's alerts could not be read: {error}", encoding="utf-8")
        if clock() < due:
            continue
        due = clock() + pause
        if not renew_once(node, ttl, call):
            NOTE.parent.mkdir(parents=True, exist_ok=True)
            NOTE.write_text(f"The claim on {node} could not be renewed (it ran out, or someone else has the machine). "
                            "The servers there may be taken away.", encoding="utf-8")
            return "could not renew"
        remote.mark_renewed(ttl, node)


if __name__ == "__main__":
    loop(sys.argv[1], int(sys.argv[2]), check=fleet.collect)
