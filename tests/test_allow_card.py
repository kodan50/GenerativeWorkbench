"""An account on another machine that may not use its graphics card is allowed to, where sudo asks no password."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("WORKBENCH_MUSTER", "/nonexistent")
from workbench import remote


class AllowCard(unittest.TestCase):
    def run_with(self, code, out):
        sent, said = [], []

        def ssh(where, command):
            sent.append(command)
            return code, out

        with mock.patch.object(remote, "ssh", ssh), mock.patch.object(remote, "say", said.append):
            remote.allow_card("u@h")
        return sent, said

    def test_a_change_is_reported(self):
        sent, said = self.run_with(0, "added\n")
        self.assertEqual(sent, [remote.CARD_ACCESS])
        self.assertIn("render and video", said[0])

    def test_nothing_is_said_when_nothing_changed(self):
        for code, out in ((0, "fine\n"), (0, "refused\n"), (255, "")):
            self.assertEqual(self.run_with(code, out)[1], [])

    def test_sudo_is_never_allowed_to_ask_for_a_password(self):
        self.assertEqual(remote.CARD_ACCESS.count("sudo"), remote.CARD_ACCESS.count("sudo -n "))


if __name__ == "__main__":
    unittest.main()
