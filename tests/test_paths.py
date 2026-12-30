"""Paths with spaces in --extra, --model-file and --lora-dir:  python -m unittest discover tests"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workbench import catalog, engines, servers
from workbench.common import Problem, words


class Words(unittest.TestCase):
    def test_plain_options_split_as_before(self):
        self.assertEqual(words("--steps 25 --cfg-scale 6.0"), ["--steps", "25", "--cfg-scale", "6.0"])
        self.assertEqual(words(""), [])

    def test_a_quoted_windows_path_is_one_argument_with_its_backslashes(self):
        self.assertEqual(words(r'--model "C:\temp\a b\model.safetensors" --offload-to-cpu'),
                         ["--model", r"C:\temp\a b\model.safetensors", "--offload-to-cpu"])

    def test_single_quotes_and_quotes_inside_a_word(self):
        self.assertEqual(words("--lora-model-dir '/home/me/my loras' --x=\"p q\""),
                         ["--lora-model-dir", "/home/me/my loras", "--x=p q"])

    def test_a_trailing_backslash_inside_quotes_is_kept(self):
        self.assertEqual(words(r'--d "C:\a b\"'), ["--d", "C:\\a b\\"])

    def test_an_empty_pair_of_quotes_is_an_empty_argument(self):
        self.assertEqual(words('--x ""'), ["--x", ""])

    def test_an_unclosed_quote_is_explained(self):
        with self.assertRaises(Problem):
            words('--model "C:\\a b')


class Command(unittest.TestCase):
    cat = catalog.load()

    def build(self, extra="", more=()):
        settings = {**self.cat["models"]["sdxl"], "options": f"{self.cat['models']['sdxl']['options']} {extra}"}
        paths = {"model": Path(r"C:\temp\a b\m.safetensors"), "vae": Path("v.safetensors")}
        with mock.patch.object(engines, "_best_device", return_value="Vulkan0"):
            return engines.command(Path("sd-server"), self.cat["kinds"]["image"], settings, paths, "127.0.0.1", 1, False, more)

    def test_extra_with_a_quoted_path_reaches_the_program_as_one_argument(self):
        cmd = self.build(r'--lora-model-dir "C:\temp\a b\loras" --offload-to-cpu')
        self.assertEqual(cmd[cmd.index("--lora-model-dir") + 1], r"C:\temp\a b\loras")
        self.assertIn("--offload-to-cpu", cmd)

    def test_the_model_path_with_spaces_is_one_argument(self):
        cmd = self.build()
        self.assertEqual(cmd[cmd.index("--model") + 1], r"C:\temp\a b\m.safetensors")

    def test_more_is_added_as_given(self):
        cmd = self.build(more=["--lora-model-dir", r"C:\a b"])
        self.assertEqual(cmd[cmd.index("--lora-model-dir") + 1], r"C:\a b")


class Starting(unittest.TestCase):
    def start(self, wanted="sdxl", **options):
        cat = catalog.load()
        got = {}

        def detached(command, log, cwd, env=None):
            if "workbench.watch" not in command:   # the watcher beside the server is started too
                got["command"] = command
            return 4242

        with mock.patch.object(servers, "running", return_value=[]), \
             mock.patch.object(servers, "_port_busy", return_value=False), \
             mock.patch.object(servers, "_save"), \
             mock.patch.object(servers, "pick_model", side_effect=lambda cat, wanted, *own: wanted), \
             mock.patch.object(servers.catalog, "installed_path", side_effect=lambda cat, e: Path("cache") / e["path"]), \
             mock.patch.object(servers.catalog, "program_path", return_value=Path("bin") / "sd-server"), \
             mock.patch.object(servers.engines, "_best_device", return_value="Vulkan0"), \
             mock.patch.object(servers.system, "start_detached", detached), \
             mock.patch.object(servers.system, "process_started_at", side_effect=[1, 1, None]), \
             mock.patch.object(servers.system, "graphics_cards", return_value=[]), \
             mock.patch.object(servers.system, "ram_free_mb", return_value=10 ** 6), \
             mock.patch.object(servers.urllib.request, "urlopen"), \
             mock.patch.object(servers, "say"):
            server, _ = servers.start(cat, wanted, keep_free=0, **options)
        return server, got["command"]

    def test_model_file_and_lora_dir_replace_the_catalog_model_and_add_the_folder(self):
        with tempfile.TemporaryDirectory(prefix="a b ") as folder:
            model = Path(folder) / "Plant Milk-Flax 1.safetensors"
            model.write_bytes(b"x")
            server, cmd = self.start(model_file=str(model), lora_dir=folder)
        self.assertEqual(cmd.count("--model"), 1)
        self.assertEqual(cmd[cmd.index("--model") + 1], str(model.resolve()))
        self.assertEqual(cmd[cmd.index("--lora-model-dir") + 1], str(Path(folder).resolve()))
        self.assertIn("--vae", cmd)
        self.assertEqual((server["model_file"], server["lora_dir"]), (str(model.resolve()), str(Path(folder).resolve())))

    def test_nothing_is_added_without_them(self):
        _, cmd = self.start()
        self.assertNotIn("--lora-model-dir", cmd)
        self.assertIn("realvisxl", cmd[cmd.index("--model") + 1].lower())

    def test_a_missing_file_or_folder_is_refused(self):
        with self.assertRaises(Problem):
            self.start(model_file="no such file.safetensors")
        with self.assertRaises(Problem):
            self.start(lora_dir="no such folder")

    def test_they_are_refused_for_other_kinds(self):
        with tempfile.TemporaryDirectory() as folder:
            for wanted in ("reason", "comfyui"):
                with self.assertRaises(Problem):
                    self.start(wanted, lora_dir=folder)


if __name__ == "__main__":
    unittest.main()
