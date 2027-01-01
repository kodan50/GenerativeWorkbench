import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workbench import cluster, install, remote, servers, storage
from workbench.common import Problem

CAT = {"kinds": {"image": {"folder": "ImageGen"}}, "apps": {}}


@unittest.skipUnless(os.name == "posix", "storage is moved on Linux only")
class Storage(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, drive = Path(folder.name) / "wb", Path(folder.name) / "drive"
        self.store = drive / "GenerativeWorkbench"
        self.root.mkdir()
        drive.mkdir()
        self.running = []
        for target, name, value in ((storage, "ROOT", self.root), (storage.catalog, "area", lambda c, k: self.root / "ImageGen"),
                                    (servers, "running", lambda: self.running)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.cached = self.root / "cache" / "models" / "abc" / "m.bin"
        self.cached.parent.mkdir(parents=True)
        self.cached.write_bytes(b"weights")
        self.used = self.root / "ImageGen" / "models" / "checkpoints" / "m.bin"
        install.link(self.cached, self.used)

    def test_moves_and_links_keeping_one_file(self):
        storage.apply(CAT, self.store)
        self.assertTrue((self.root / "cache" / "models").is_symlink())
        self.assertEqual(self.used.read_bytes(), b"weights")
        self.assertEqual(self.cached.stat().st_ino, self.used.stat().st_ino)
        self.assertTrue(str(self.used.resolve()).startswith(str(self.store.resolve())))
        self.assertTrue((self.root / "cache" / "user-models").is_dir())
        self.assertEqual(storage.apply(CAT, self.store), [])

    def test_waits_while_a_server_runs(self):
        self.running = [{"model": "m"}]
        self.assertEqual(storage.apply(CAT, self.store), [])
        self.assertFalse((self.root / "cache" / "models").is_symlink())

    def test_missing_drive_is_an_error(self):
        with self.assertRaisesRegex(Problem, "mounted"):
            storage.apply(CAT, self.store.parent / "gone" / "GenerativeWorkbench")
        self.assertEqual(self.cached.read_bytes(), b"weights")

    def test_a_drive_that_went_away_is_noticed(self):
        storage.apply(CAT, self.store)
        self.store.rename(self.store.with_name("away"))
        with self.assertRaisesRegex(Problem, "mounted"):
            storage.apply(CAT, None)

    def test_a_different_file_there_is_not_overwritten(self):
        other = self.store / "cache" / "models" / "abc" / "m.bin"
        other.parent.mkdir(parents=True)
        other.write_bytes(b"something else")
        with self.assertRaisesRegex(Problem, "differs"):
            storage.apply(CAT, self.store)
        self.assertEqual(self.cached.read_bytes(), b"weights")

    def said(self, **answer):
        with mock.patch.object(cluster, "muster_command", lambda: "muster"), mock.patch.object(storage.system, "PLATFORM", "linux"), \
                mock.patch.object(cluster, "call", lambda *a, **k: {"ok": True, **answer}):
            return storage.wanted()

    def test_its_own_folder_under_the_root(self):
        self.assertEqual(self.said(store="/big", mode="prefer", available=True), Path("/big/GenerativeWorkbench"))
        self.assertIsNone(self.said(store=str(self.root.parent), mode="require", available=True))
        with self.assertRaisesRegex(Problem, "requires"):
            self.said(store="/big", mode="require", available=True)
        with self.assertRaisesRegex(Problem, "mounted"):
            self.said(store="/big", mode="prefer", available=False)


class Root(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(remote._FOLDERS, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def folder(self, answer, code=0):
        with mock.patch.object(remote, "ssh", lambda *a, **k: (code, answer)):
            remote._FOLDERS.clear()
            return remote.folder("u@h")

    def test_where_the_workbench_goes(self):
        self.assertEqual(self.folder("", 2), "GenerativeWorkbench")
        self.assertEqual(self.folder('{"ok":true,"store":"/big","mode":"prefer","available":true}'), "GenerativeWorkbench")
        self.assertEqual(self.folder('{"ok":true,"store":"/big","mode":"require","available":true}'), "/big/GenerativeWorkbench")
        with self.assertRaisesRegex(Problem, "mounted"):
            self.folder('{"ok":true,"store":"/big","mode":"require","available":false}')


class Flags(unittest.TestCase):
    def check(self, **profile):
        calls = []
        def call(*args, **_):
            calls.append(args)
            return {"ok": True, "id": "f1"}
        p = {"name": "a", "online": True, "store": "/big", "flags": [], **profile}
        with mock.patch.object(cluster, "call", call):
            cluster.check_storage([p])
            return calls, p, cluster.remote({**p, "gpus": [{"name": "NVIDIA GeForce GTX 1070", "mem_mb": 8192}]})

    def test_a_missing_folder_is_flagged_and_the_computer_left_alone(self):
        calls, p, machine = self.check(store_ok=False)
        self.assertEqual(calls[0][:4], ("flag", "a", "--for", "storage"))
        self.assertTrue(machine["cards"][0]["flagged"])
        self.assertIn("/big", machine["blocked"])
        self.assertFalse(any(" " in word for word in calls[0]))

    def test_our_flag_is_cleared_when_the_folder_is_back(self):
        calls, p, machine = self.check(store_ok=True, flags=[{"id": "f1", "gpu": None, "for": ["storage"], "by": "workbench"}])
        self.assertEqual(calls, [("unflag", "a", "f1", "--by", "workbench")])
        self.assertFalse(machine["cards"][0]["flagged"])

    def test_someone_elses_flag_stays(self):
        calls, p, machine = self.check(store_ok=True, flags=[{"id": "f2", "gpu": None, "for": ["storage"], "by": "sam", "reason": "x"}])
        self.assertEqual(calls, [])
        self.assertTrue(machine["cards"][0]["flagged"])


if __name__ == "__main__":
    unittest.main()
