import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workbench import addons, apps
from workbench.common import Problem

HASH = "--hash=sha256:" + "a" * 64
LOCK = f"# made by uv\nthing==1.2 \\\n    {HASH} \\\n    {HASH}\n    # via -r in.txt\nwin==3 ; sys_platform == 'win32' \\\n    {HASH}\n"


class Addons(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.top = Path(temp.name)
        patch = mock.patch.object(addons, "ROOT", self.top / "workbench root")
        patch.start()
        self.addCleanup(patch.stop)
        self.calls = []

    def describe(self, lock=LOCK, name="tool", extra=""):
        (self.top / "requirements.lock").write_text(lock, encoding="utf-8")
        path = self.top / "addon.toml"
        path.write_text(f'name = "{name}"\npython = "3.12"\npackages = "requirements.lock"\n{extra}', encoding="utf-8")
        return path

    def fake_uv(self, *args):
        self.calls.append(args)
        if args[0] == "venv":
            python = apps.python_in(Path(args[2]))
            python.parent.mkdir(parents=True)
            python.write_text("")

    def test_a_locked_list_is_read(self):
        self.assertEqual(addons.requirements(LOCK), ["thing==1.2", "win==3"])

    def test_anything_not_pinned_and_checksummed_is_refused(self):
        for bad in ("thing", "thing==1.2", f"thing>=1 {HASH}", f"--index-url http://x/simple\nthing==1 {HASH}",
                    f"-e . {HASH}", f"thing @ https://x/y.whl {HASH}", f"thing==1 ; x @ y {HASH}",
                    f"-r other.txt", f"thing==1 --no-binary=:all: {HASH}", "# only a comment"):
            with self.subTest(bad=bad), self.assertRaises(Problem):
                addons.requirements(bad)

    def test_a_name_cannot_leave_the_folder(self):
        for name in ("..", "a/b", "A", ""):
            with self.subTest(name=name), self.assertRaises(Problem):
                addons.read(self.describe(name=name))

    def test_import_names_cannot_carry_code(self):
        with self.assertRaises(Problem):
            addons.read(self.describe(extra='imports = ["os; print(1)"]\n'))

    def test_plan_changes_nothing(self):
        plan = addons.plan(self.describe())
        self.assertFalse(plan["current"])
        self.assertFalse((self.top / "workbench root").exists())

    def test_add_then_python_then_remove(self):
        path = self.describe()
        with mock.patch.object(apps, "_uv", self.fake_uv):
            done = addons.add(path)
        self.assertEqual(str(addons.python_of("tool")), done["path"])
        self.assertTrue(addons.plan(path)["current"])
        self.assertIn("--require-hashes", self.calls[1])
        self.assertIn("--only-binary", self.calls[1])
        self.assertEqual([a["name"] for a in addons.installed()], ["tool"])
        self.assertFalse(addons.plan(self.describe(lock=f"thing==2 {HASH}\n"))["current"])
        addons.remove("tool")
        self.assertEqual(addons.installed(), [])

    def test_a_failed_install_does_not_count(self):
        def fail(*args):
            raise Problem("no")
        with mock.patch.object(apps, "_uv", fail), self.assertRaises(Problem):
            addons.add(self.describe())
        with self.assertRaises(Problem) as caught:
            addons.python_of("tool")
        self.assertEqual(caught.exception.code, "no_addon")

    FILE = ('[[files]]\nrepo = "a/b"\npath = "m.safetensors"\nrevision = "' + "c" * 40 + '"\n'
            'sha256 = "' + "d" * 64 + '"\nbytes = 5\nto = "x/m.safetensors"\n')

    def test_a_model_file_must_be_pinned_data_that_stays_in_its_folder(self):
        for old, new in (('"x/m.safetensors"', '"../m.safetensors"'), ('"x/m.safetensors"', '"c:/m.safetensors"'),
                         ('"m.safetensors"', '"m.ckpt"'), ('"a/b"', '"https://evil/x"'), ("c" * 40, "main"), ("d" * 64, "")):
            with self.subTest(new=new), self.assertRaises(Problem):
                addons.read(self.describe(extra=self.FILE.replace(old, new)))

    def test_files_are_fetched_and_a_group_only_when_asked_for(self):
        extra = self.FILE + self.FILE.replace('x/m.', 'y/m.') + 'group = "more"\n'
        path = self.describe(extra=extra)
        fetched = []

        def fake_download(url, dest, checksum):
            fetched.append(url)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text("x")
        with mock.patch.object(apps, "_uv", self.fake_uv), mock.patch.object(addons.install, "download", fake_download), \
                mock.patch.object(addons, "CACHE", self.top / "cache"), \
                mock.patch.object(addons.catalog, "CACHE", self.top / "cache"):
            done = addons.add(path)
            self.assertTrue((Path(done["files"]) / "x" / "m.safetensors").exists())
            self.assertFalse((Path(done["files"]) / "y").exists())
            self.assertFalse(addons.plan(path, ["more"])["current"])
            calls = len(self.calls)
            addons.add(path, ["more"])
            self.assertEqual(len(self.calls), calls)   # the environment was not rebuilt
            self.assertTrue(addons.plan(path)["current"])
            # compressed and deleted: still installed, and nothing to download
            for copy in [*(self.top / "cache" / "models").rglob("*.safetensors"), *Path(done["files"]).rglob("*.safetensors")]:
                copy.unlink()
            with mock.patch.object(addons.catalog, "packed", lambda _: True):
                self.assertTrue(addons.plan(path, ["more"])["current"])
                self.assertEqual(addons.plan(path, ["more"])["download_bytes"], 0)
            self.assertFalse(addons.plan(path, ["more"])["current"])
        self.assertTrue(fetched[0].startswith("https://huggingface.co/a/b/resolve/" + "c" * 40))
        with self.assertRaises(Problem):
            addons.plan(path, ["nothing"])


if __name__ == "__main__":
    unittest.main()
