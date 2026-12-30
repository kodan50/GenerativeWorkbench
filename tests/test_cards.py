"""Splitting a text model across several cards, on pretend cards."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import catalog, engines, ram, system

CARDS = [("Quadro P4000", 8192), ("Quadro M2000", 4096)]
LISTED = [("Vulkan0", "Intel UHD"), ("Vulkan1", "Quadro M2000 (4096 MiB)"), ("Vulkan2", "Quadro P4000 (8192 MiB)")]


class Cards(unittest.TestCase):
    def device(self, kind, all_cards):
        with mock.patch.object(system, "graphics_cards", return_value=CARDS), \
                mock.patch.object(engines, "_devices", return_value=LISTED), \
                mock.patch.object(ram, "all_cards", return_value=all_cards):
            cmd = engines.command(Path("llama-server"), {"name": kind, "options": ""}, {"options": ""},
                                  {}, "127.0.0.1", 1, False)
        return cmd[cmd.index("--device") + 1]

    def test_one_card_unless_asked(self):
        self.assertEqual(self.device("text", False), "Vulkan2")

    def test_all_cards_without_built_in_graphics(self):
        self.assertEqual(self.device("text", True), "Vulkan1,Vulkan2")

    def test_only_text_is_split(self):
        self.assertEqual(self.device("vision", True), "Vulkan2")

    def test_sizes_add_up_for_text_only(self):
        cat = {"kinds": {"text": {}, "vision": {}},
               "models": {k: {"kind": k, "rank": 1, "gpu_mb": 12000, "ram_mb": 1} for k in ("text", "vision")}}
        self.assertEqual(catalog.fits(cat, 8192, 32000, 12288), {"text": "recommended", "vision": "too big"})


if __name__ == "__main__":
    unittest.main()
