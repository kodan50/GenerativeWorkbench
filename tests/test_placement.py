"""Several servers at once, each on a card of its own, on pretend cards."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import catalog, engines, ram, servers, system
from workbench.common import Problem

CARDS = [("Quadro M2000", 4096), ("Quadro P4000", 8192)]
TWINS = [("Tesla T4", 16384), ("Tesla T4", 16384)]
LISTED = [("Vulkan0", "Quadro M2000 (4096 MiB)"), ("Vulkan1", "Quadro P4000 (8192 MiB)")]
LISTED_TWINS = [("Vulkan0", "Tesla T4 (16384 MiB)"), ("Vulkan1", "Tesla T4 (16384 MiB)")]


def held(model, kind, cards):
    return {"model": model, "kind": kind, "cards": cards}


class Place(unittest.TestCase):
    def test_the_largest_free_card(self):
        self.assertEqual(servers.place(CARDS, []), [1])

    def test_a_second_server_gets_the_card_the_first_left(self):
        self.assertEqual(servers.place(CARDS, [held("sdxl", "image", [1])]), [0])

    def test_no_free_card_is_explained(self):
        both = [held("sdxl", "image", [1]), held("qwen", "text", [0])]
        with self.assertRaises(Problem) as why:
            servers.place(CARDS, both)
        self.assertIn("qwen", str(why.exception))
        self.assertIn("sdxl", str(why.exception))

    def test_a_chosen_card_that_is_taken_names_who_has_it(self):
        with self.assertRaises(Problem) as why:
            servers.place(CARDS, [held("sdxl", "image", [1])], wanted_card=1)
        self.assertIn("sdxl", str(why.exception))
        self.assertEqual(servers.place(CARDS, [held("sdxl", "image", [1])], wanted_card=0), [0])

    def test_a_card_that_does_not_exist_is_refused(self):
        with self.assertRaises(Problem):
            servers.place(CARDS, [], wanted_card=2)

    def test_text_may_spread_over_the_free_cards_only(self):
        self.assertEqual(servers.place(CARDS, [], split=True), [0, 1])
        self.assertEqual(servers.place(CARDS, [held("sdxl", "image", [1])], split=True), [0])

    def test_servers_on_the_cpu_hold_no_card(self):
        self.assertEqual(servers.place(CARDS, [held("whisper", "text", [])]), [1])


class Devices(unittest.TestCase):
    def device(self, cards, listed, use, kind="vision", all_cards=False):
        with mock.patch.object(system, "graphics_cards", return_value=cards), \
                mock.patch.object(engines, "_devices", return_value=listed), \
                mock.patch.object(ram, "all_cards", return_value=all_cards):
            cmd = engines.command(Path("llama-server"), {"name": kind, "options": ""}, {"options": ""},
                                  {}, "127.0.0.1", 1, False, cards=use)
        return cmd[cmd.index("--device") + 1]

    def test_the_card_it_was_given_not_the_largest(self):
        self.assertEqual(self.device(CARDS, LISTED, [0]), "Vulkan0")
        self.assertEqual(self.device(CARDS, LISTED, [1]), "Vulkan1")

    def test_two_cards_with_the_same_name_are_told_apart_by_order(self):
        self.assertEqual(self.device(TWINS, LISTED_TWINS, [1]), "Vulkan1")
        self.assertEqual(self.device(TWINS, LISTED_TWINS, [0]), "Vulkan0")

    def test_text_given_two_cards_uses_both(self):
        self.assertEqual(self.device(CARDS, LISTED, [0, 1], kind="text"), "Vulkan0,Vulkan1")

    def test_text_given_one_free_card_uses_only_it_even_when_all_cards_is_on(self):
        self.assertEqual(self.device(CARDS, LISTED, [0], kind="text", all_cards=True), "Vulkan0")


class Side_by_side(unittest.TestCase):
    """start() with another server already recorded."""
    def start(self, wanted, current, **options):
        cat = catalog.load()
        saved = []
        with mock.patch.object(servers, "running", return_value=current), \
             mock.patch.object(servers, "_port_busy", return_value=False), \
             mock.patch.object(servers, "_save", side_effect=saved.append), \
             mock.patch.object(servers, "pick_model", side_effect=lambda cat, w, *own: w), \
             mock.patch.object(servers.catalog, "installed_path", side_effect=lambda cat, e: Path("cache") / e["path"]), \
             mock.patch.object(servers.catalog, "program_path", return_value=Path("bin") / "sd-server"), \
             mock.patch.object(servers.engines, "_devices", return_value=LISTED), \
             mock.patch.object(servers.system, "start_detached", return_value=4242), \
             mock.patch.object(servers.system, "process_started_at", side_effect=[1, 1, 1, None]), \
             mock.patch.object(servers.system, "graphics_cards", return_value=CARDS), \
             mock.patch.object(servers.system, "ram_free_mb", return_value=10 ** 6), \
             mock.patch.object(servers.urllib.request, "urlopen"), \
             mock.patch.object(servers, "say"):
            server, already = servers.start(cat, wanted, keep_free=0, **options)
        return server, already, saved

    def test_the_new_server_keeps_the_old_one_in_the_record(self):
        other = {"model": "qwen", "kind": "text", "cards": [1], "pid": 1}
        server, already, saved = self.start("sdxl", [other])
        self.assertFalse(already)
        self.assertEqual(server["cards"], [0])
        self.assertEqual(server["card_names"], ["Quadro M2000"])
        self.assertEqual(saved[0], [other, server])

    def test_asking_again_for_what_runs_changes_nothing(self):
        mine = {"model": "sdxl", "kind": "image", "cards": [1], "pid": 1, "lan": False}
        server, already, saved = self.start("image", [mine])
        self.assertTrue(already)
        self.assertEqual(saved, [])

    def test_a_different_model_of_the_same_kind_must_wait_for_the_first_to_stop(self):
        mine = {"model": "sdxl", "kind": "image", "cards": [1], "pid": 1, "lan": False}
        with self.assertRaises(Problem) as why:
            self.start("flux2-klein", [mine])
        self.assertIn("workbench stop image", str(why.exception))

    def test_a_program_runs_alone(self):
        other = {"model": "qwen", "kind": "text", "cards": [1], "pid": 1}
        with self.assertRaises(Problem):
            self.start("koboldcpp", [other])
        prog = {"model": "koboldcpp", "kind": "koboldcpp", "cards": [1], "pid": 1, "exclusive": True}
        with self.assertRaises(Problem):
            self.start("sdxl", [prog])

    def test_the_card_can_be_chosen(self):
        server, _, _ = self.start("sdxl", [], card=0)
        self.assertEqual(server["cards"], [0])


if __name__ == "__main__":
    unittest.main()
