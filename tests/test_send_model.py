"""A model this computer already has is sent to the other machine instead of being downloaded there again."""
import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("WORKBENCH_MUSTER", "/nonexistent")
from workbench import catalog, remote, sync
from workbench.common import Problem

from test_sync import There


class SendModel(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.there = There()
        self.said = []
        self.cat = {"models": {"m": {"kind": "image", "files": {"model": "a", "vae": "b"}}},
                    "files": {f"image/{k}": {"path": f"x/{k}.gguf", "sha256": hashlib.sha256(k.encode()).hexdigest(), "kind": "image"}
                              for k in ("a", "b")}}
        for p in [mock.patch.dict(remote._FOLDERS, clear=True), mock.patch.object(catalog, "CACHE", self.dir), mock.patch.object(sync, "HASHES", self.dir / "hashes.json"),
                  mock.patch.object(sync, "stream", self.there.copy), mock.patch.object(remote, "ssh", self.there.ssh),
                  mock.patch.object(remote, "say", self.said.append), mock.patch.object(sync, "say", self.said.append)]:
            p.start()
            self.addCleanup(p.stop)

    def have(self, key, data=None):
        path = catalog.cached(self.cat["files"][f"image/{key}"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(key.encode() if data is None else data)

    def place(self, key):
        entry = self.cat["files"][f"image/{key}"]
        return f"GenerativeWorkbench/cache/models/{entry['sha256']}/{key}.gguf"

    def test_what_this_computer_has_goes_into_the_download_cache_over_there(self):
        self.have("a")
        self.have("b")
        remote.send_model(self.cat, "u@h", "m")
        self.assertEqual(sorted(self.there.files), sorted([self.place("a"), self.place("b")]))

    def test_a_file_already_there_is_not_sent_again(self):
        self.have("a")
        remote.send_model(self.cat, "u@h", "m")
        remote.send_model(self.cat, "u@h", "m")
        self.assertEqual(len(self.there.sent), 1)

    def test_what_this_computer_lacks_is_left_to_be_downloaded(self):
        self.have("b")
        remote.send_model(self.cat, "u@h", "m")
        self.assertEqual(list(self.there.files), [self.place("b")])

    def test_a_damaged_local_file_is_not_kept_and_does_not_stop_the_start(self):
        self.have("a", b"not what the catalog says")
        self.have("b")
        remote.send_model(self.cat, "u@h", "m")
        self.assertNotIn(self.place("a"), self.there.files)
        self.assertIn(self.place("b"), self.there.files)
        self.assertTrue(any("downloaded over there" in line for line in self.said))

    def test_a_failed_copy_does_not_stop_the_start(self):
        def broken(local, where, path):
            raise Problem("could not copy.")
        self.have("a")
        with mock.patch.object(sync, "stream", broken):
            remote.send_model(self.cat, "u@h", "m")
        self.assertTrue(any("downloaded over there" in line for line in self.said))

    def test_something_that_is_not_in_the_catalog_is_ignored(self):
        remote.send_model({}, "u@h", "m")
        self.assertEqual(self.there.sent, [])


if __name__ == "__main__":
    unittest.main()
