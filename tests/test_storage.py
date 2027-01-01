import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workbench import install, servers, storage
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


if __name__ == "__main__":
    unittest.main()
