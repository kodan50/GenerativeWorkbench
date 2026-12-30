"""The memory watcher, with the computer's memory pretended."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workbench import watch


class Watcher(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.note = Path(folder.name) / "note.txt"
        self.killed = []

    def run_watch(self, free, alive):
        with mock.patch.object(watch, "NOTE", self.note), \
             mock.patch.object(watch.system, "ram_free_mb", mock.Mock(side_effect=free)), \
             mock.patch.object(watch.system, "process_started_at", mock.Mock(side_effect=alive)), \
             mock.patch.object(watch.system, "kill", self.killed.append):
            return watch.watch(42, 7, 1536, pause=0)

    def test_stops_the_server_when_memory_runs_low(self):
        self.assertTrue(self.run_watch(free=[9000, 4000, 1000], alive=[7, 7, 7]))
        self.assertEqual(self.killed, [42])
        self.assertIn("1.0 GB", self.note.read_text())

    def test_leaves_alone_a_server_that_ends_by_itself(self):
        self.assertFalse(self.run_watch(free=[9000], alive=[7, None]))
        self.assertEqual(self.killed, [])
        self.assertFalse(self.note.exists())

    def test_never_touches_another_program_given_the_same_number(self):
        self.assertFalse(self.run_watch(free=[10], alive=[8]))
        self.assertEqual(self.killed, [])


if __name__ == "__main__":
    unittest.main()
