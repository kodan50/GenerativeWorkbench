import unittest
from unittest import mock

from workbench import triggers
from workbench.common import Problem


class Triggers(unittest.TestCase):
    PLAN = {"current": False, "download_bytes": 2_700_000_000}

    def test_nothing_is_set_up_without_a_yes(self):
        for as_json, keyboard in ((True, True), (False, False)):
            with mock.patch.object(triggers.addons, "plan", lambda *_: self.PLAN), \
                    mock.patch.object(triggers.addons, "add") as add, \
                    mock.patch.object(triggers, "interactive", lambda: keyboard):
                data, text = triggers.run(["a.safetensors"], as_json=as_json)
            self.assertFalse(data["done"])
            self.assertIn("--yes", text)
            add.assert_not_called()

    def test_a_model_needs_pictures(self):
        with self.assertRaises(Problem):
            triggers.run(["a.safetensors"], model="anime")


if __name__ == "__main__":
    unittest.main()
