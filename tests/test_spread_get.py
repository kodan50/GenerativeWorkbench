"""`workbench get image --spread`: this computer first (so it has the usual port), then every other computer that can run the job."""
import argparse
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("WORKBENCH_MUSTER", "/nonexistent")

from workbench import bench, cluster, pool, remote, servers
from workbench.common import Problem

ARGS = dict(command="get", names=["image"], model_file=None, lora_dir=None, extra="", keep_free=1.5, local=False, spread=True, max_computers=None)


def plan_for(placed):
    return [{"plan": {"placed": placed}}]


class SpreadGet(unittest.TestCase):
    def setUp(self):
        self.asked = []
        remote_done = {"where": "alpha, beta", "nodes": ["alpha", "beta"], "servers": [
            {"job": "image", "url": "http://127.0.0.1:8191", "node": "alpha"}, {"job": "image", "url": "http://127.0.0.1:8192", "node": "beta"}]}
        for p in [mock.patch.object(cluster, "here", lambda: {"node": "this computer", "local": True}), mock.patch.object(bench, "load", lambda: {}),
                  mock.patch.object(servers, "running", lambda: []),
                  mock.patch.object(remote, "spread", lambda cat, job, **kw: self.asked.append(("remote", job, kw)) or remote_done)]:
            p.start()
            self.addCleanup(p.stop)

    run_local = staticmethod(lambda args: (_ for _ in ()).throw(AssertionError("ran here")))

    def go(self, **over):
        return pool.get({}, argparse.Namespace(**{**ARGS, **over}), ["image"], ["image"], {}, self.run_local)

    def test_this_computer_comes_first_when_it_can_run_the_job(self):
        def fake_run(args):
            self.asked.append(("local", args.command, args.kinds))
            return {"servers": [{"job": "image", "url": "http://127.0.0.1:8190"}]}, ""
        self.run_local = fake_run
        with mock.patch.object(cluster, "options", lambda *a, **k: plan_for(1)):
            data, text = self.go()
        self.assertEqual([x["url"][-4:] for x in data["servers"]], ["8190", "8191", "8192"])
        self.assertEqual(data["nodes"], ["this computer", "alpha", "beta"])
        self.assertEqual(data["servers"][0]["node"], "this computer")
        self.assertTrue(data["spread"])
        self.assertEqual(self.asked[0], ("local", "ensure", ["image"]))
        self.assertIn("(on beta)", text)

    def test_a_computer_that_cannot_run_it_is_not_asked(self):
        with mock.patch.object(cluster, "options", lambda *a, **k: plan_for(0)):
            data, _ = self.go()
        self.assertEqual(data["nodes"], ["alpha", "beta"])

    def test_the_limit_reaches_the_remote_part(self):
        with mock.patch.object(cluster, "options", lambda *a, **k: plan_for(0)):
            self.go(max_computers=1)
        self.assertEqual(self.asked[0][2]["limit"], 1)

    def test_this_computer_alone_is_enough(self):
        def no_remote(cat, job, **kw):
            raise Problem("no other computer can run image right now")
        self.run_local = lambda a: ({"servers": [{"job": "image", "url": "http://127.0.0.1:8190"}]}, "")
        with mock.patch.object(cluster, "options", lambda *a, **k: plan_for(1)), mock.patch.object(remote, "spread", no_remote):
            data, _ = self.go()
        self.assertEqual(data["nodes"], ["this computer"])

    def test_nothing_anywhere_is_an_error(self):
        def no_remote(cat, job, **kw):
            raise Problem("no other computer can run image right now")
        with mock.patch.object(cluster, "options", lambda *a, **k: plan_for(0)), mock.patch.object(remote, "spread", no_remote):
            with self.assertRaises(Problem):
                self.go()


if __name__ == "__main__":
    unittest.main()
