"""Compressing unused models and bringing them back, with a stand-in for SmartPack."""
import hashlib
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from workbench import addons, apps, catalog, common, packed

# Does what packed.py asks of SmartPack; the "archive" is JSON: {folder/name: the file, as hex}.
FAKE = '''
import json, sys
from pathlib import Path
command, args = sys.argv[1], sys.argv[2:]
if command in ("c", "a"):
    if command == "c":
        args = args[2:]   # --recovery N
    dest = Path(args[0])
    held = json.loads(dest.read_text()) if dest.exists() else {}
    for folder in map(Path, args[1:]):
        held.update({f"{folder.name}/{f.name}": f.read_bytes().hex() for f in folder.iterdir()})
    dest.write_text(json.dumps(held))
    Path(args[0] + ".par2").write_text("x")
elif command == "protect":
    Path(args[0] + ".par2").write_text("x")
elif command in ("t", "x"):
    text = Path(args[0]).read_text()
    if text.startswith("damaged"):
        sys.exit(4)
    if command == "x":
        name = args[args.index("--only") + 1]
        (Path(args[1]) / name.split("/")[-1]).write_bytes(bytes.fromhex(json.loads(text)[name]))
'''
DATA = b"".join(bytes((n, n)) for n in range(200)) * 50


class Packed(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        fake = self.root / "smartpack"
        fake.write_text(FAKE, encoding="utf-8")
        for target, name, value in ((catalog, "ROOT", self.root), (catalog, "CACHE", self.root / "cache"),
                                    (addons, "ROOT", self.root), (addons, "CACHE", self.root / "cache")):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        env = mock.patch.dict(os.environ, {"WORKBENCH_SMARTPACK": str(fake)})
        env.start()
        self.addCleanup(env.stop)
        self.entry = {"path": "m.gguf", "sha256": hashlib.sha256(DATA).hexdigest(), "bytes": len(DATA), "folder": "f", "kind": "text"}
        self.cat = {"kinds": {"text": {"folder": "Text", "program": {"name": "p", "executable": "p"}}},
                    "files": {"text/m": self.entry}, "models": {"m": {"kind": "text", "files": {"model": "m"}}}, "apps": {}}
        self.cached = catalog.cached(self.entry)
        self.placed = catalog.installed_path(self.cat, self.entry)
        for path in (self.cached, self.placed):
            path.parent.mkdir(parents=True)
        self.cached.write_bytes(DATA)
        os.link(self.cached, self.placed)

    def pack_all(self, running=(), days=0, names=()):
        for name, sources in packed.unarchived(self.cat, names).items():
            packed.add(name, sources)
        found, skipped = packed.candidates(self.cat, list(running), days, names)
        return [packed.delete(self.cat, row) for row in found], skipped

    def test_both_names_go_and_come_back_and_the_archive_stays(self):
        freed, _ = self.pack_all()
        self.assertEqual(freed, [len(DATA)])
        self.assertFalse(self.cached.exists() or self.placed.exists())
        self.assertTrue(catalog.packed(self.entry))
        self.assertEqual(catalog.to_download(self.cat, "m"), 0)
        packed.ready(self.cat, "m")
        self.assertEqual(self.cached.read_bytes(), DATA)
        self.assertTrue(os.path.samefile(self.cached, self.placed))
        self.assertTrue(packed.archive(self.entry).is_file())
        self.assertTrue((packed.folder() / "index.json").is_file())

    def test_nothing_is_deleted_that_is_not_archived(self):
        found, _ = packed.candidates(self.cat, [], days=0)
        self.assertEqual(packed.delete(self.cat, found[0]), 0)
        self.assertTrue(self.cached.exists())

    def test_a_failed_test_records_nothing(self):
        real = packed._run

        def run(*args):
            if args[0] == "t":
                raise common.Problem("failed")
            return real(*args)

        with mock.patch.object(packed, "_run", run), self.assertRaises(common.Problem):
            self.pack_all()
        self.assertFalse(catalog.packed(self.entry))
        self.assertTrue(self.cached.exists())

    def test_another_folder(self):
        packed.configure(folder=str(self.root / "server"))
        self.pack_all()
        self.assertTrue((self.root / "server" / "m.smpk").is_file())
        self.assertTrue(catalog.packed(self.entry))
        packed.configure(folder=str(self.root / "gone"))
        self.assertFalse(catalog.packed(self.entry))
        self.assertFalse(packed.recall(self.cat, self.entry))

    def test_adding_renews_recovery_files_that_were_moved(self):
        self.pack_all()
        (packed.folder() / "m.smpk.par2").unlink()
        other = dict(self.entry, path="n.gguf", sha256=hashlib.sha256(b"n" * 99).hexdigest(), bytes=99)
        self.cat["files"]["text/n"] = other
        self.cat["models"]["m-2"] = {"kind": "text", "files": {"model": "n"}}
        catalog.cached(other).parent.mkdir(parents=True)
        catalog.cached(other).write_bytes(b"n" * 99)
        self.pack_all()
        self.assertTrue((packed.folder() / "m.smpk.par2").is_file())
        self.assertEqual(packed.archive(other), packed.archive(self.entry))

    def test_very_large_models_are_packed_only_when_named(self):
        with mock.patch.object(packed, "MAX_MODEL_GB", len(DATA) / 2e9):
            self.assertEqual(packed.unarchived(self.cat), {})
            freed, skipped = self.pack_all()
            self.assertEqual(freed, [])
            self.assertIn("not archived", skipped[0]["why"])
            freed, _ = self.pack_all(names=("m",))
        self.assertEqual(freed, [len(DATA)])

    def test_families(self):
        for model, family in (("sdxl", "sdxl"), ("animagine-xl", "sdxl"), ("anima-base", "anima"), ("flux3-klein", "flux"),
                              ("qwen-image-21", "qwen-image"), ("qwen3.6-35b", "qwen"), ("gemmabible", "gemma"), ("ltx25-q4", "ltx25")):
            self.assertEqual(packed.family(model), family)

    def test_recently_used_is_left(self):
        packed.touch([self.entry])
        freed, skipped = self.pack_all(days=30)
        self.assertEqual(freed, [])
        self.assertIn("used 0 day", skipped[0]["why"])

    def test_running_servers_model_is_left(self):
        freed, skipped = self.pack_all(running=[{"model": "reason", "backend_model": "m"}])
        self.assertEqual(freed, [])
        self.assertTrue(self.cached.exists())

    def test_linked_from_elsewhere_is_left(self):
        os.link(self.cached, self.root / "mine.gguf")
        freed, skipped = self.pack_all()
        self.assertEqual(freed, [])
        self.assertIn("something else", skipped[0]["why"])

    def test_never_used_counts_from_when_the_record_began(self):
        os.utime(self.cached, (0, 0))
        freed, skipped = self.pack_all(days=30)
        self.assertEqual(freed, [])

    def test_running_program_holds_its_folder(self):
        self.cat["apps"]["ui"] = {"folder": "Text"}
        freed, _ = self.pack_all(running=[{"model": "ui"}])
        self.assertEqual(freed, [])

    def test_program_start_unpacks_its_folder(self):
        self.cat["apps"]["ui"] = {"folder": "Text"}
        self.pack_all()
        packed.ready_app(self.cat, "ui")
        self.assertEqual(self.placed.read_bytes(), DATA)

    def test_automatic_run_packs_only_the_stale(self):
        packed.auto(self.cat, lambda: [])
        self.assertTrue(self.cached.exists())
        packed.configure(days=0)
        packed.auto(self.cat, lambda: [])
        self.assertTrue(catalog.packed(self.entry))
        self.assertIn("deleted", (catalog.CACHE / "usage.log").read_text(encoding="utf-8"))

    def install_addon(self):
        """An add-on with one model file, as `addon add` leaves it."""
        data = b"w" * 4000
        sha = hashlib.sha256(data).hexdigest()
        top = self.root / "Addons" / "tool"
        cached, placed = self.root / "cache" / "models" / sha / "w.safetensors", top / "files" / "sd" / "w.safetensors"
        for path in (cached, placed, apps.python_in(top / "venv")):
            path.parent.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(data)
        os.link(cached, placed)
        apps.python_in(top / "venv").write_text("")
        (top / ".installed").write_text(json.dumps({"name": "tool", "model_files": [
            {"to": "sd/w.safetensors", "sha256": sha, "bytes": len(data)}]}), encoding="utf-8")
        return cached, placed, data

    def test_an_addons_files_are_compressed_and_come_back_when_it_is_used(self):
        cached, placed, data = self.install_addon()
        self.pack_all(names=["tool"])
        self.assertFalse(cached.exists() or placed.exists())
        self.assertTrue(self.cached.exists())   # only the add-on was asked for
        self.assertTrue((packed.folder() / "addon-tool.smpk").is_file())
        addons.python_of("tool")
        self.assertEqual(placed.read_bytes(), data)
        self.assertTrue(os.path.samefile(cached, placed))

    def test_an_addons_recently_used_files_are_left(self):
        cached, _, _ = self.install_addon()
        addons.python_of("tool")
        self.pack_all(days=30)
        self.assertTrue(cached.exists())

    def test_an_addon_with_a_damaged_archive_says_so(self):
        self.install_addon()
        self.pack_all(names=["tool"])
        (packed.folder() / "addon-tool.smpk").write_text("damaged")
        with self.assertRaises(common.Problem):
            addons.python_of("tool")

    def test_setup_gets_par2_once_and_only_for_the_bundled_smartpack(self):
        bundled = self.root / "bundled"
        bundled.mkdir()
        (bundled / "smartpack").write_text("")
        name = "par2.exe" if os.name == "nt" else "par2"
        fetched = []

        def download(url, dest, checksum):
            fetched.append((url, checksum))
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(dest, "w") as z:
                z.writestr(name, "program")

        with mock.patch.object(packed, "BUNDLED", bundled), mock.patch.object(packed.install, "download", download):
            self.pack_all()   # WORKBENCH_SMARTPACK is set: nothing is fetched
            self.assertEqual(fetched, [])
            if os.name == "nt":
                self.assertEqual(packed.setup(), ["par2"])
                self.assertEqual(packed.setup(), [])
                self.assertEqual((bundled / name).read_text(), "program")
                self.assertEqual(len(fetched[0][1]), 64)

    def test_damaged_archive_is_kept_for_repair(self):
        self.pack_all()
        packed.archive(self.entry).write_text("damaged")
        self.assertFalse(packed.recall(self.cat, self.entry))
        self.assertTrue(packed.archive(self.entry).is_file())


if __name__ == "__main__":
    unittest.main()
