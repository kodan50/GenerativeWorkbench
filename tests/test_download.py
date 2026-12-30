"""Downloading, with the server pretended."""
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workbench import install
from workbench.common import Problem

DATA = bytes(range(256)) * 1000


class Reply(io.BytesIO):
    def __init__(self, body, status, length):
        super().__init__(body)
        self.status, self.headers = status, {"Content-Length": str(length), "Accept-Ranges": "bytes"}


class Download(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dest = Path(folder.name) / "model.bin"
        self.asked = []
        for target, name in ((install, "say"), (install.time, "sleep")):
            patch = mock.patch.object(target, name)
            patch.start()
            self.addCleanup(patch.stop)

    def serve(self, *sizes):
        """Each connection gives that many bytes and then closes."""
        sizes = list(sizes)

        def urlopen(request, timeout):
            start = int(request.get_header("Range", "bytes=0-")[6:-1])
            self.asked.append(start)
            return Reply(DATA[start:start + sizes.pop(0)], 206 if start else 200, len(DATA) - start)

        return mock.patch.object(install.urllib.request, "urlopen", urlopen)

    def fetch(self):
        install.download("http://example.invalid/model.bin", self.dest, hashlib.sha256(DATA).hexdigest())

    def test_carries_on_after_the_connection_closes_early(self):
        with self.serve(1000, 2000, len(DATA)):
            self.fetch()
        self.assertEqual(self.asked, [0, 1000, 3000])
        self.assertEqual(self.dest.read_bytes(), DATA)

    def test_gives_up_but_keeps_what_it_has(self):
        with self.serve(5000, 0, 0, 0), self.assertRaises(Problem):
            self.fetch()
        self.assertEqual(self.dest.with_name("model.bin.part").stat().st_size, 5000)

    def test_reconnects_a_slow_one_a_limited_number_of_times(self):
        outcomes = ["slow"] * install.RECONNECTS + ["done"]
        allowed = []

        def fetch(url, part, name, may_reconnect):
            allowed.append(may_reconnect)
            part.write_bytes(DATA)
            return outcomes.pop(0)

        with mock.patch.object(install, "_fetch", fetch):
            self.fetch()
        self.assertEqual(allowed, [True] * install.RECONNECTS + [False])


if __name__ == "__main__":
    unittest.main()
