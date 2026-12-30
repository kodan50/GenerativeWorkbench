"""`workbench computers`: one look at every computer and which servers run where."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("WORKBENCH_MUSTER", "/nonexistent")

from workbench import cluster, computers, remote, servers
from workbench.common import Problem

NODES = {"nodes": [{"name": "alpha", "state": "claimed", "load": 0.5, "claim": {"owner": "me@here", "job": "workbench-image"}, "self": False},
                   {"name": "beta", "state": "claimed", "load": 1.0, "claim": {"owner": "other@place", "job": "render"}, "self": False},
                   {"name": "gamma", "state": "off", "load": None, "claim": None, "self": True}]}
SESSION = {"sessions": [{"node": "alpha", "tunnels_alive": {"8191": False, "8081": True}, "keepalive_alive": True, "claim_ends_in_s": 600,
                         "servers": [{"kind": "image", "model": "sdxl", "url": "http://127.0.0.1:8191", "remote_url": "http://127.0.0.1:8190", "card_names": ["P4000"]},
                                     {"kind": "vision", "model": "vl7", "url": "http://127.0.0.1:8081", "card_names": ["M2000"]}]}]}


def patches(status=SESSION, nodes=NODES, muster="/x/muster", local=()):
    return [mock.patch.object(cluster, "muster_command", lambda: muster), mock.patch.object(cluster, "call", lambda *a, **k: nodes),
            mock.patch.object(remote, "status", lambda: status), mock.patch.object(servers, "running", lambda: list(local))]


class Overview(unittest.TestCase):
    def run_it(self, **kw):
        stack = patches(**kw)
        for p in stack:
            p.start()
            self.addCleanup(p.stop)
        return computers.overview()

    def test_without_muster_it_says_so_and_still_lists_this_computer(self):
        data = self.run_it(muster=None, local=[{"kind": "image", "model": "m", "url": "http://127.0.0.1:8190", "port": 8190}])
        self.assertFalse(data["muster"])
        self.assertEqual(data["computers"], [])
        self.assertEqual(data["this_computer"]["servers"][0]["port"], 8190)

    def test_each_computer_has_its_state_holder_and_servers(self):
        data = self.run_it()
        by = {c["node"]: c for c in data["computers"]}
        self.assertTrue(data["muster"])
        self.assertTrue(by["alpha"]["ours"])
        self.assertEqual([s["kind"] for s in by["alpha"]["servers"]], ["image", "vision"])
        self.assertEqual(by["alpha"]["claim_ends_in_s"], 600)
        self.assertEqual((by["beta"]["ours"], by["beta"]["held_by"], by["beta"]["held_for"], by["beta"]["servers"]), (False, "other@place", "render", []))
        self.assertTrue(by["gamma"]["gateway"])

    def test_a_server_through_another_port_keeps_both_addresses_and_its_tunnel_state(self):
        image = next(s for c in self.run_it()["computers"] if c["node"] == "alpha" for s in c["servers"] if s["kind"] == "image")
        self.assertEqual((image["url"], image["remote_url"], image["port"], image["tunnel_alive"]), ("http://127.0.0.1:8191", "http://127.0.0.1:8190", 8191, False))

    def test_muster_not_answering_is_reported_not_raised(self):
        for p in [mock.patch.object(cluster, "muster_command", lambda: "/x"), mock.patch.object(servers, "running", lambda: []),
                  mock.patch.object(cluster, "call", mock.Mock(side_effect=Problem("did not answer")))]:
            p.start()
            self.addCleanup(p.stop)
        data = computers.overview()
        self.assertTrue(data["muster"])
        self.assertIn("did not answer", data["error"])

    def test_the_text_form_names_who_holds_what(self):
        text = computers.lines(self.run_it())
        self.assertIn("alpha: claimed (ours)", text)
        self.assertIn("held by other@place for render", text)
        self.assertIn("(TUNNEL DOWN)", text)
        self.assertEqual(computers.lines({"muster": False}), "Muster is not installed here: only this computer is used.")


if __name__ == "__main__":
    unittest.main()
