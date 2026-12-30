import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from workbench import modelfile
from workbench.common import Problem


def make(folder, name, cut=0, header=None):
    table = header or {"a": {"dtype": "F16", "shape": [4], "data_offsets": [0, 8]}, "b": {"dtype": "F16", "shape": [4], "data_offsets": [8, 16]}}
    raw = json.dumps(table).encode()
    data = struct.pack("<Q", len(raw)) + raw + b"x" * 16
    path = Path(folder) / name
    path.write_bytes(data[:len(data) - cut])
    return path


class Checking(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_whole_file_passes(self):
        modelfile.check(make(self.tmp.name, "ok.safetensors"))

    def test_cut_file_is_reported_with_a_code(self):
        with self.assertRaises(Problem) as got:
            modelfile.check(make(self.tmp.name, "cut.safetensors", cut=5))
        self.assertEqual(got.exception.code, "bad_file")
        self.assertEqual(got.exception.info["file"], "cut.safetensors")
        self.assertIn("incomplete", str(got.exception))
        self.assertIn("Download it again", str(got.exception))

    def test_cut_header_is_reported(self):
        path = Path(self.tmp.name) / "h.safetensors"
        path.write_bytes(struct.pack("<Q", 5000) + b"{}")
        with self.assertRaises(Problem) as got:
            modelfile.check(path)
        self.assertEqual(got.exception.code, "bad_file")

    def test_other_files_and_missing_files_pass(self):
        (Path(self.tmp.name) / "m.ckpt").write_bytes(b"anything")
        modelfile.check(Path(self.tmp.name) / "m.ckpt")
        modelfile.check(Path(self.tmp.name) / "none.safetensors")


if __name__ == "__main__":
    unittest.main()
