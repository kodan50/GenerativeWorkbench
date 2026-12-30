"""Dropped cards and crashes: what is recorded, when a card is marked, and what Muster is told. Nothing real is started."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workbench import fleet, health, servers, watch
from workbench.common import Problem

SERVER = {"kind": "image", "model": "sdxl", "card": 0, "card_name": "NVIDIA RTX"}
LOSS = b"loading\nggml_vulkan: vk::Queue::submit: ErrorDeviceLost\n"


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.boot = 1000
        for target, name, value in ((health, "FILE", self.folder / "health.json"), (fleet, "FILE", self.folder / "fleet.json"),
                                    (watch, "NOTE", self.folder / "note.txt"), (health.system, "boot_time", lambda: self.boot),
                                    (health.system, "graphics_cards", lambda: [("NVIDIA RTX", 8000)])):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)


class Watched(Base):
    def run_watch(self, log, alive=(7, 7, None)):
        path, killed = self.folder / "server.log", []
        path.write_bytes(log)
        with mock.patch.object(watch.system, "process_started_at", mock.Mock(side_effect=alive)), \
             mock.patch.object(watch.system, "ram_free_mb", return_value=10 ** 6), \
             mock.patch.object(watch.system, "kill", killed.append):
            watch.watch(42, 7, 0, pause=0, log=str(path), server=SERVER)
        return killed

    def test_a_lost_card_stops_the_server_and_the_second_one_marks_the_card(self):
        self.assertEqual(self.run_watch(LOSS), [42])
        self.assertEqual(health.cards()[0]["flagged_for"], [])
        self.run_watch(LOSS)
        self.assertEqual(health.cards()[0]["flagged_for"], ["image"])
        self.assertTrue(health.alerts()[0]["needs_reboot"])
        self.boot += 3600                                    # restarted: the card is back
        self.assertEqual((health.cards()[0]["flagged_for"], health.alerts()), ([], []))

    def test_a_crash_is_reported_but_marks_nothing(self):
        for _ in range(3):
            self.run_watch(b"out of memory\n", alive=(7, None))
        self.assertEqual([(a["type"], a["count"], a["needs_reboot"]) for a in health.alerts()], [("crashed", 3, False)])
        self.assertEqual(health.marked(), {})

    def test_a_server_we_stopped_is_not_a_crash(self):
        health.expect_stop(42, 7)
        self.run_watch(b"", alive=(7, None))
        self.assertEqual(health.alerts(), [])

    def test_a_marked_card_is_not_picked_unless_asked_for(self):
        with self.assertRaises(Problem):
            servers.place([("NVIDIA RTX", 8000)], [], marked={0})
        self.assertEqual(servers.place([("NVIDIA RTX", 8000)], [], wanted_card=0, marked={0}), [0])


class Muster(Base):
    ALERT = {"type": "card_lost", "kind": "image", "card": 0, "card_name": "AMD Radeon RX 580", "boot": 1000,
             "needs_reboot": True, "message": "dropped."}

    def setUp(self):
        super().setUp()
        self.calls, self.remote_boot, self.flags = [], 1000, []

        def muster(*args, **kwargs):
            self.calls.append(args)
            if args[0] == "profile":
                return {"nodes": [{"gpus": [{"name": "Intel UHD", "mem_mb": None}, {"name": "AMD Ellesmere [Radeon RX 580]", "mem_mb": 8192}]}]}
            if args[0] == "flags":
                return {"ok": True, "flags": [{"id": i} for i in self.flags]}
            if args[0] == "flag":
                self.flags.append("f1")
            return {"ok": True, "id": "f1"}

        def there(where, args, timeout=None):
            self.calls.append(("there", *args))
            return {"boot": self.remote_boot, "alerts": [dict(self.ALERT)] if self.remote_boot == 1000 else []}

        for target, name, value in ((fleet.cluster, "call", muster), (fleet.remote, "run_there", there),
                                    (fleet.remote, "target", lambda node: "u@h")):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def said(self, verb):
        return [c for c in self.calls if c[0] == verb]

    def test_flagged_once_and_cleared_after_a_restart(self):
        fleet.collect("amd", "u@h")
        fleet.collect("amd", "u@h")
        self.assertEqual(self.said("flag"), [("flag", "amd", "--gpu", "1", "--for", "image", "--by", "workbench",
                                              "--reason", "card-dropped-twice-reboot")])
        self.remote_boot = 9000
        fleet.review({"amd"})
        self.assertEqual(self.said("unflag"), [("unflag", "amd", "f1", "--by", "workbench")])
        self.assertEqual(fleet.alerts(), [])

    def test_a_flag_the_user_takes_off_makes_that_computer_forget(self):
        fleet.collect("amd", "u@h")
        self.flags.clear()
        fleet.review({"amd"})
        self.assertIn(("there", "health", "--clear"), self.calls)
        self.assertEqual(self.said("unflag"), [])

    def test_a_computer_that_stops_answering_is_reported_after_three_looks(self):
        with mock.patch.object(fleet.remote, "run_there", side_effect=Problem("x")), \
             mock.patch.object(fleet.remote, "ssh", return_value=(255, "")):
            for n in range(3):
                self.assertEqual(len(fleet.collect("amd", "u@h")), 1 if n == 2 else 0)
        self.assertEqual(self.said("flag"), [])


if __name__ == "__main__":
    unittest.main()
