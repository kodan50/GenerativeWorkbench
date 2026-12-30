"""The reasoning service in the menu."""
import unittest
from unittest import mock

from workbench import catalog, menu


def answers(*given):
    """Pretends the person types these, one for each question."""
    return mock.patch.object(menu, "ask", side_effect=list(given))


class Listing(unittest.TestCase):
    def setUp(self):
        self.cat = catalog.load()

    def categories(self, installed):
        with mock.patch.object(menu.catalog, "installed", lambda cat, name: name in installed), \
             mock.patch.object(menu.apps, "installed", return_value=False):
            return dict(menu.installed_by_type(self.cat))

    def test_shown_once_a_text_model_is_installed(self):
        found = self.categories({"qwen3.5-4b"})
        self.assertEqual(found[menu.REASONING], [(None, ["reason"])])

    def test_not_shown_without_a_text_model(self):
        self.assertNotIn(menu.REASONING, self.categories({"sd15"}))

    def test_an_image_model_does_not_count(self):
        self.assertNotIn(menu.REASONING, self.categories({"sd15", "z-image-turbo"}))

    def test_it_has_a_title_and_a_label_that_names_the_model_behind_it(self):
        self.assertIn("Reasoning service", menu.title_of(self.cat, "reason"))
        self.assertEqual(menu.title_of(self.cat, "sd15"), self.cat["models"]["sd15"]["title"])
        self.assertEqual(menu.label({"model": "reason", "backend_model": "qwen3.5-9b"}), "reason (qwen3.5-9b)")
        self.assertEqual(menu.label({"model": "sd15"}), "sd15")


class ChoosingTheModel(unittest.TestCase):
    def setUp(self):
        self.cat = catalog.load()

    def choose(self, installed, *typed):
        with mock.patch.object(menu.catalog, "installed", lambda cat, name: name in installed), \
             mock.patch.object(menu, "say"), answers(*typed) as ask:
            return menu.choose_reasoning_model(self.cat), ask.call_count

    def test_the_only_text_model_is_used_without_asking(self):
        self.assertEqual(self.choose({"qwen3.5-4b"}), ("qwen3.5-4b", 0))

    def test_with_several_the_largest_is_the_default(self):
        self.assertEqual(self.choose({"qwen3.5-4b", "qwen3.5-9b"}, ""), ("qwen3.5-9b", 1))

    def test_a_smaller_one_can_be_picked(self):
        self.assertEqual(self.choose({"qwen3.5-4b", "qwen3.5-9b"}, "1")[0], "qwen3.5-4b")

    def test_back_returns_nothing(self):
        self.assertIsNone(self.choose({"qwen3.5-4b", "qwen3.5-9b"}, "0")[0])
        self.assertIsNone(self.choose({"qwen3.5-4b", "qwen3.5-9b"}, "x")[0])


class Running(unittest.TestCase):
    """Run a model -> Reasoning service."""

    def run_it(self, running, *typed, model="qwen3.5-9b"):
        cat = catalog.load()
        server = {"model": "reason", "backend_model": model, "url": "http://127.0.0.1:8083", "lan": False}
        with mock.patch.object(menu, "choose_installed", return_value="reason"), \
             mock.patch.object(menu, "choose_reasoning_model", return_value=model), \
             mock.patch.object(menu.servers, "running", return_value=running), \
             mock.patch.object(menu.servers, "stop") as stop, \
             mock.patch.object(menu.servers, "start", return_value=(server, False)) as start, \
             mock.patch.object(menu, "offer_shared"), mock.patch.object(menu, "say") as say, answers(*typed):
            menu.run_model(cat)
        return start, stop, say

    def test_it_is_started_with_the_chosen_model_and_says_where_to_send_tasks(self):
        start, stop, say = self.run_it([], "n")   # no network access
        start.assert_called_once()
        self.assertEqual((start.call_args.args[1], start.call_args.kwargs["use"]), ("reason", "qwen3.5-9b"))
        stop.assert_not_called()
        self.assertIn("http://127.0.0.1:8083/reason", say.call_args.args[0])

    def test_another_server_is_stopped_only_after_a_yes(self):
        other = [{"model": "sd15"}]
        start, stop, _ = self.run_it(other, "n")
        start.assert_not_called()
        stop.assert_not_called()
        start, stop, _ = self.run_it(other, "y", "n")
        stop.assert_called_once()
        start.assert_called_once()

    def test_the_same_service_with_the_same_model_is_left_running(self):
        running = [{"model": "reason", "backend_model": "qwen3.5-9b", "url": "u", "lan": False}]
        start, stop, _ = self.run_it(running, "n")
        stop.assert_not_called()

    def test_the_same_service_with_another_model_is_restarted_after_a_yes(self):
        running = [{"model": "reason", "backend_model": "qwen3.5-4b", "url": "u", "lan": False}]
        start, stop, _ = self.run_it(running, "y", "n")
        stop.assert_called_once()
        self.assertEqual(start.call_args.kwargs["use"], "qwen3.5-9b")


if __name__ == "__main__":
    unittest.main()
