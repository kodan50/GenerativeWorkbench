"""Copying your own files: how far it is, awkward names, and leaving out a model file that would not be used."""
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import catalog, sync
from workbench.common import Problem


class Ssh:
    """A pretend ssh program that keeps what is piped into it."""
    def __init__(self, code=0):
        self.code, self.got, self.command = code, io.BytesIO(), None

    def __call__(self, command, stdin, stdout, stderr):
        self.command = command[-1]
        self.stdin = mock.Mock(write=self.got.write)
        return self

    def wait(self):
        return self.code


class Stream(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "80's Fusion.safetensors"
        self.file.write_bytes(b"0123456789")
        self.said = []
        for p in [mock.patch.object(sync, "say", self.said.append), mock.patch.object(sync, "BLOCK", 4), mock.patch.object(sync, "EVERY", 0)]:
            p.start()
            self.addCleanup(p.stop)

    def test_the_file_arrives_whole_and_says_how_far_it_is(self):
        ssh = Ssh()
        with mock.patch.object(sync.subprocess, "Popen", ssh):
            sync.stream(self.file, "u@h", "there/80's Fusion.safetensors.part")
        self.assertEqual(ssh.got.getvalue(), b"0123456789")
        self.assertEqual(ssh.command, "cat > 'there/80'\\''s Fusion.safetensors.part'")
        self.assertEqual([line.split(": ")[1].split("%")[0] for line in self.said], ["40", "80", "100"])

    def test_a_failed_copy_is_a_problem(self):
        with mock.patch.object(sync.subprocess, "Popen", Ssh(code=255)), self.assertRaises(Problem):
            sync.stream(self.file, "u@h", "x")


class OwnModel(unittest.TestCase):
    CAT = {"models": {"m": {"kind": "image", "files": {"model": "a", "vae": "b"}}, "t": {"kind": "text", "files": {"model": "a"}}},
           "files": {f"{kind}/{k}": {"path": k} for kind in ("image", "text") for k in ("a", "b")}}

    def test_only_the_model_file_is_left_out(self):
        self.assertEqual(sorted(catalog.files_needed(self.CAT, "m")), ["model", "vae"])
        self.assertEqual(sorted(catalog.files_needed(self.CAT, "m", own_model=True)), ["vae"])
        self.assertEqual(sorted(catalog.files_needed(self.CAT, "t", own_model=True)), ["model"])


if __name__ == "__main__":
    unittest.main()
