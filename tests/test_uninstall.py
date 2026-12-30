"""Uninstall on a pretend install: kinds that share a folder, what is removed and what is kept."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import catalog, install


class Uninstall(unittest.TestCase):
    def test_shared_folder(self):
        cat = {"kinds": {"text": {"folder": "TextGen"}, "koboldcpp": {"folder": "TextGen"}}}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ("TextGen/koboldcpp/program", "TextGen/data/settings"):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text("x")
            only = root / "TextGen" / "models" / "mine.gguf"
            only.parent.mkdir()
            only.write_bytes(bytes(1_000_001))
            with mock.patch.object(catalog, "ROOT", root), mock.patch.object(install, "CACHE", root / "cache"):
                install.uninstall(cat)
            self.assertEqual([p.name for p in (root / "TextGen").iterdir()], ["data"])
            self.assertTrue((root / "cache" / "custom" / "TextGen" / "models" / "mine.gguf").is_file())


if __name__ == "__main__":
    unittest.main()
