"""Checks the catalogs without downloading anything:  python -m unittest discover tests"""
import re
import unittest
from pathlib import Path
from unittest import mock

from workbench import catalog, engines


class Catalogs(unittest.TestCase):
    cat = catalog.load()

    def test_every_model_names_files_that_exist(self):
        for name in self.cat["models"]:
            self.assertTrue(catalog.files(self.cat, name), name)

    def test_every_file_is_pinned(self):
        for name, f in self.cat["files"].items():
            self.assertRegex(f["sha256"], r"^[0-9a-f]{64}$", name)
            self.assertRegex(f["revision"], r"^[0-9a-f]{40}$", name)
            self.assertGreater(f["bytes"], 0, name)

    def test_every_ready_made_program_is_pinned_for_both_systems(self):
        for name, app in self.cat["apps"].items():
            for system in ("windows", "linux") if "download" in app else ():
                self.assertRegex(app["download"][system]["sha256"], r"^[0-9a-f]{64}$", name)

    def test_every_agent_is_pinned_for_both_systems(self):
        for name, agent in self.cat["agents"].items():
            for system in ("windows", "linux"):
                self.assertRegex(agent["download"][system]["sha256"], r"^[0-9a-f]{64}$", name)

    def test_a_split_model_gives_the_program_only_its_first_part(self):
        files = catalog.files(self.cat, "glm-5.3")
        paths = {option: catalog.installed_path(self.cat, e) for option, e in files.items()}
        with mock.patch.object(engines, "_best_device", return_value="Vulkan0"):
            cmd = engines.command(Path("llama-server"), self.cat["kinds"]["text"], self.cat["models"]["glm-5.3"],
                                  paths, "127.0.0.1", 1, False)
        self.assertEqual(cmd.count("--model"), 1)
        self.assertIn("00001-of-", cmd[cmd.index("--model") + 1])
        self.assertGreater(len(files), 1)
        self.assertEqual(len({p.parent for p in paths.values()}), 1)

    def test_forge_settings_carry_its_version_mark(self):
        self.assertEqual(self.cat["apps"]["forge"]["settings"]["VERSION_UID"], "PY313")

    def test_no_unused_files(self):
        used = {f"{m['kind']}/{k}" for m in self.cat["models"].values() for k in [*m["files"].values(), *m.get("more", [])]}
        self.assertEqual(set(self.cat["files"]) - used, set())

    def test_two_files_never_share_a_place(self):
        places = {}
        for f in self.cat["files"].values():
            place = catalog.installed_path(self.cat, f)
            self.assertEqual(places.setdefault(place, f["sha256"]), f["sha256"], str(place))

    def test_an_8_gb_card_gets_one_recommendation_of_each_kind(self):
        fit = catalog.fits(self.cat, 8192, 32000)
        best = sorted(n for n, f in fit.items() if f == "recommended")
        self.assertEqual(best, ["ace-step", "qwen2.5-vl-7b", "qwen3.5-9b", "wan22-5b", "z-image-turbo"])
        self.assertEqual(fit["z-image-turbo-q8"], "fits")
        self.assertEqual(fit["qwen2.5-vl-7b-q8"], "slower")
        self.assertEqual(fit["ace-step-large"], "slower")
        self.assertEqual(fit["ace-step-max"], "slower")


if __name__ == "__main__":
    unittest.main()
