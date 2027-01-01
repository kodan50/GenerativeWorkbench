"""Sharing the trigger test pictures between computers, with stand-ins for the image servers."""
import contextlib
import importlib.util
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from workbench import triggerpaint
from workbench.common import ROOT, Problem

HAS_NUMPY = all(importlib.util.find_spec(m) for m in ("numpy", "PIL", "safetensors"))


class Server(unittest.TestCase):
    def test_a_computer_with_a_session_is_left_alone(self):
        with mock.patch.object(triggerpaint.remote, "sessions", lambda: {"busy": {}}), \
                mock.patch.object(triggerpaint.remote, "stop") as stop:
            with self.assertRaises(Problem):
                with triggerpaint.server("busy", "a", "b"):
                    pass
        stop.assert_not_called()

    def test_the_server_is_stopped_on_the_way_out(self):
        tunnel = {"port": 8191, "remote_port": 8190}
        calls = lambda where, args: {"running": [], "url": "http://127.0.0.1:8190"}
        remote = triggerpaint.remote
        with mock.patch.object(remote, "target", lambda n: "u@h"), mock.patch.multiple(remote, sessions=lambda: {}, run_there=calls,
                                 prepare=mock.DEFAULT, _save=mock.DEFAULT, stop=mock.DEFAULT,
                                 open_tunnel=lambda *a, **k: tunnel, _local_port=lambda *a: 8191) as mocks, \
                mock.patch.object(triggerpaint.remote, "folder", lambda where: "GenerativeWorkbench"), \
                mock.patch.object(triggerpaint.sync, "model_file", lambda *a, **k: "/m"), \
                mock.patch.object(triggerpaint.sync, "lora_folder", lambda *a, **k: ("/l", 1)):
            with triggerpaint.server("free", "a", "b") as url:
                self.assertEqual(url, "http://127.0.0.1:8191")
        mocks["stop"].assert_called_once_with(node="free", quiet=True)


class Image:
    def __init__(self, who):
        self.who = who

    def save(self, path, **_):
        Path(path).write_text(self.who)


@unittest.skipUnless(HAS_NUMPY, "needs the scan's own Python packages")
class Sharing(unittest.TestCase):
    def setUp(self):
        sys.path.append(str(ROOT / "ModelScanner" / "triggerscan"))
        import check_words
        self.check = check_words
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.words = ["", "oil", "wild", "stone", "horse"]
        self.said = []

    def painter(self, name, fails_on=None, wait_for=None):
        case = self

        class Painter:
            def draw(self, prompt, negative, seed, count, lora, strength):
                if fails_on and prompt.startswith(fails_on):
                    wait_for.set()
                    raise OSError("card gone")
                if wait_for and not fails_on:
                    wait_for.wait(10)
                return [Image(name) for _ in range(count)]

        @contextlib.contextmanager
        def make():
            yield Painter()
        return make

    def test_a_failed_computer_hands_its_word_on(self):
        failed = threading.Event()
        painters = {"this computer": self.painter("this", wait_for=failed),
                    "other": self.painter("other", fails_on="oil", wait_for=failed)}
        done = self.check.draw_words(self.words, painters, self.folder, 0.8, say=self.said.append)
        self.assertEqual(sorted(done), sorted(self.words[1:]))
        self.assertEqual(done["oil"], "this computer")
        self.assertIn("other was left out: card gone", self.said)
        self.assertEqual(json.loads((self.folder / "drawn_by.json").read_text())["oil"], "this computer")
        self.assertEqual(self.check.picture(self.folder, 0, "oil", "on", 11).read_text(), "this")

    def test_finished_pictures_are_not_drawn_again(self):
        self.check.draw_words(self.words, {"this computer": self.painter("this")}, self.folder, 0.8, say=self.said.append)

        def never():
            raise AssertionError("nothing should be started")
        self.said.clear()
        done = self.check.draw_words(self.words, {"this computer": never}, self.folder, 0.8, say=self.said.append)
        self.assertEqual(len(done), 4)
        self.assertEqual(self.said, [])


if __name__ == "__main__":
    unittest.main()
