"""Sending your own model files to another machine once, with a pretend ssh and copy."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import sync
from workbench.common import Problem


class There:
    """A pretend machine: files by path with their hash; understands the few commands sync sends."""
    def __init__(self):
        self.files, self.sent, self.corrupt, self.made = {}, [], False, []

    def ssh(self, where, command):
        if command.startswith("~/muster/muster store"):
            return 2, ""           # no root folder there
        if command == "echo $HOME":
            return 0, "/home/u\n"
        if command.startswith("mkdir"):
            self.made.append(command)
            return 0, ""
        if "sha256sum" in command:
            path = command.split("sha256sum '")[1].split("'")[0]
            return (0, self.files[path] + "\n") if path in self.files else (1, "")
        if " mv -f " in command:
            src, dst = [p.split("'")[0] for p in command.split("mv -f '")[1].split("' '")]
            self.files[dst] = self.files.pop(src)
            return 0, ""
        if command.startswith("rm -f"):
            return 0, ""
        raise AssertionError(command)

    def copy(self, local, where, remote):
        self.sent.append(Path(local).name)
        self.files[remote] = "bad" if self.corrupt else sync.sha256(local)


class Sync(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        patcher = mock.patch.object(sync, "HASHES", self.dir / "hashes.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.there = There()

    def write(self, name, data=b"x"):
        path = self.dir / name
        path.write_bytes(data)
        return path

    def test_a_checkpoint_is_sent_once_and_found_by_its_hash(self):
        ck = self.write("my model.safetensors", b"abc")
        first = sync.model_file("u@h", ck, self.there.ssh, self.there.copy)
        again = sync.model_file("u@h", ck, self.there.ssh, self.there.copy)
        self.assertEqual(first, again)
        self.assertEqual(self.there.sent, ["my model.safetensors.part"[:-5]])
        self.assertTrue(first.startswith("/home/u/GenerativeWorkbench/cache/user-models/"))
        self.assertTrue(first.endswith("/my model.safetensors"))

    def test_a_changed_file_is_sent_again_to_a_new_place(self):
        ck = self.write("m.safetensors", b"one")
        a = sync.model_file("u@h", ck, self.there.ssh, self.there.copy)
        ck.write_bytes(b"two!")
        b = sync.model_file("u@h", ck, self.there.ssh, self.there.copy)
        self.assertNotEqual(a, b)
        self.assertEqual(len(self.there.sent), 2)

    def test_a_damaged_copy_is_not_kept(self):
        self.there.corrupt = True
        with self.assertRaises(Problem):
            sync.model_file("u@h", self.write("m.safetensors"), self.there.ssh, self.there.copy)
        self.assertFalse([p for p in self.there.files if not p.endswith(".part")])

    def test_loras_keep_their_names_and_only_new_or_changed_ones_are_sent(self):
        folder = self.dir / "loras"
        folder.mkdir()
        (folder / "a.safetensors").write_bytes(b"1")
        (folder / "b.safetensors").write_bytes(b"2")
        (folder / "notes.txt").write_text("not a lora")
        path, sent = sync.lora_folder("u@h", folder, self.there.ssh, self.there.copy)
        self.assertEqual((path, sent), ("/home/u/GenerativeWorkbench/cache/user-loras", 2))
        (folder / "b.safetensors").write_bytes(b"22")
        (folder / "c.safetensors").write_bytes(b"3")
        _, sent = sync.lora_folder("u@h", folder, self.there.ssh, self.there.copy)
        self.assertEqual(sent, 2)   # b changed, c is new, a was already there
        self.assertEqual(sorted(self.there.sent), ["a.safetensors", "b.safetensors", "b.safetensors", "c.safetensors"])

    def test_an_empty_lora_folder_still_exists_over_there(self):
        folder = self.dir / "empty"
        folder.mkdir()
        path, sent = sync.lora_folder("u@h", folder, self.there.ssh, self.there.copy)
        self.assertEqual(sent, 0)
        self.assertTrue([m for m in self.there.made if "user-loras" in m])

    def test_a_file_is_read_once(self):
        ck = self.write("m.safetensors", b"abc")
        sync.sha256(ck)
        with mock.patch("builtins.open", side_effect=AssertionError("read again")):
            sync.sha256(ck)


if __name__ == "__main__":
    unittest.main()
