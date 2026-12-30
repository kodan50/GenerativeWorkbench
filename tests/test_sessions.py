"""Sessions: names, the checks before restoring, saving and deleting. No server and no model."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workbench import catalog, sessions
from workbench.common import Problem


class Sessions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patch = mock.patch.object(sessions, "FOLDER", Path(temp.name))
        patch.start()
        self.addCleanup(patch.stop)
        self.cat = catalog.load()
        self.model = "qwen4-35b"

    def saved(self, tokens=100, name="job"):
        def slot(url, action, filename):
            (sessions.folder(name) / filename).write_bytes(b"x" * tokens)
            return {"n_saved": tokens}
        with mock.patch.object(sessions, "_slot", slot):
            return sessions.save({"session": name, "url": "", "context": 32768})

    def test_names(self):
        for bad in ("", "..", "a/b", "a\\b", ".hidden", "x" * 65):
            with self.assertRaises(Problem):
                sessions.folder(bad)

    def test_save_then_resume(self):
        self.assertFalse(sessions.prepare(self.cat, "job", self.model, 32768, "studio")[1])
        self.saved()
        record, has_memory = sessions.prepare(self.cat, "job", self.model, 32768)
        self.assertTrue(has_memory)
        self.assertEqual((record["owner"], record["tokens"]), ("studio", 100))
        self.assertEqual([r["name"] for r in sessions.listed("studio")], ["job"])
        self.assertEqual(sessions.listed("other"), [])

    def test_an_idle_server_keeps_what_was_saved(self):
        sessions.prepare(self.cat, "job", self.model, 32768)
        self.saved(100)
        self.saved(0)
        self.assertEqual((sessions.folder("job") / sessions.MEMORY).stat().st_size, 100)

    def test_refusals_leave_the_memory_alone(self):
        sessions.prepare(self.cat, "job", self.model, 32768, "studio")
        self.saved(100)
        for model, context, owner in (("qwen3.6-35b", 32768, None), (self.model, 50, None), (self.model, 32768, "other")):
            with self.assertRaises(Problem):
                sessions.prepare(self.cat, "job", model, context, owner)
        self.assertTrue((sessions.folder("job") / sessions.MEMORY).exists())

    def test_a_new_program_version_starts_from_nothing(self):
        sessions.prepare(self.cat, "job", self.model, 32768)
        self.saved()
        self.cat["kinds"]["text"]["program"] = {"name": "newer"}
        self.assertFalse(sessions.prepare(self.cat, "job", self.model, 32768)[1])

    def test_the_commands(self):
        from workbench.__main__ import parser, run
        sessions.prepare(self.cat, "job", self.model, 32768, "studio")
        self.assertEqual([r["name"] for r in run(parser().parse_args(["session", "list"]))[0]["sessions"]], ["job"])
        with mock.patch("workbench.servers.running", lambda: []), mock.patch("workbench.servers._save", lambda s: None):
            with self.assertRaises(Problem):
                run(parser().parse_args(["session", "delete", "job", "--owner", "other"]))
            self.assertEqual(run(parser().parse_args(["session", "delete", "--owner", "studio"]))[0]["deleted"], ["job"])

    def test_delete(self):
        sessions.prepare(self.cat, "job", self.model, 32768)
        sessions.delete("job")
        self.assertEqual(sessions.listed(), [])
        with self.assertRaises(Problem):
            sessions.delete("job")


if __name__ == "__main__":
    unittest.main()
