import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from workbench import update
from workbench.common import Problem


def git(*a, cwd=None):
    subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True,
                   env={**__import__("os").environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


class Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        r = Path(self.tmp.name)
        self.origin, self.work, self.other = r / "origin.git", r / "work", r / "other"
        git("init", "--bare", "-b", "main", str(self.origin))
        git("clone", str(self.origin), str(self.work))
        (self.work / "a.txt").write_text("1")
        git("add", ".", cwd=self.work)
        git("commit", "-m", "one", cwd=self.work)
        git("push", "origin", "HEAD:main", cwd=self.work)
        git("clone", str(self.origin), str(self.other))        # a second person who pushes later

    def push_more(self, text="2"):
        (self.other / "a.txt").write_text(text)
        git("commit", "-am", "more", cwd=self.other)
        git("push", "origin", "HEAD:main", cwd=self.other)


class Checkout(Repo):
    def test_check_then_update_fast_forwards_and_keeps_other_files(self):
        (self.work / "models").mkdir()
        (self.work / "models" / "big.bin").write_text("mine")           # untracked: models and pictures must survive
        with mock.patch.object(update, "ROOT", self.work):
            data, text = update.update(only_check=True)
            self.assertFalse(data["newer"])
            self.assertIn("Up to date", text)
            self.push_more()
            data, text = update.update(only_check=True)
            self.assertTrue(data["newer"])
            self.assertFalse(data["updated"])
            self.assertEqual((self.work / "a.txt").read_text(), "1")      # --check changed nothing
            data, text = update.update()
            self.assertTrue(data["updated"])
        self.assertEqual((self.work / "a.txt").read_text(), "2")
        self.assertEqual((self.work / "models" / "big.bin").read_text(), "mine")

    def test_hand_edited_program_files_stop_the_update_untouched(self):
        (self.work / "a.txt").write_text("edited by hand")
        self.push_more()
        with mock.patch.object(update, "ROOT", self.work):
            with self.assertRaises(Problem) as e:
                update.update()
        self.assertEqual((e.exception.code, e.exception.info["step"]), ("update_failed", "dirty"))
        self.assertEqual((self.work / "a.txt").read_text(), "edited by hand")

    def test_commits_of_its_own_cannot_be_fast_forwarded(self):
        (self.work / "b.txt").write_text("local")
        git("add", ".", cwd=self.work)
        git("commit", "-m", "local", cwd=self.work)
        self.push_more()
        with mock.patch.object(update, "ROOT", self.work):
            with self.assertRaises(Problem) as e:
                update.update()
        self.assertEqual(e.exception.info["step"], "merge")

    def test_another_branch_is_looked_up_and_a_missing_one_is_a_problem(self):
        with mock.patch.object(update, "ROOT", self.work):
            with self.assertRaises(Problem) as e:
                update.check(branch="nope")
            self.assertEqual(e.exception.info["step"], "look")
            git("push", "origin", "HEAD:feature", cwd=self.work)
            c = update.check(branch="feature")
            self.assertTrue(c["switching"] and c["newer"])
            with self.assertRaises(Problem) as e:
                update.update(branch="feature")                          # a checkout is switched with git, not here
            self.assertEqual(e.exception.info["step"], "branch")

    def test_unreachable_repository_is_explained_not_a_traceback(self):
        with mock.patch.object(update, "ROOT", self.work):
            with self.assertRaises(Problem) as e:
                update.check(repo=str(Path(self.tmp.name) / "no-such.git"))
        self.assertEqual(e.exception.code, "update_failed")


class Cleanup(unittest.TestCase):
    def test_read_only_files_do_not_stop_the_clean_up(self):
        import os
        import stat
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "update-src" / ".git" / "objects"
            d.mkdir(parents=True)
            f = d / "pack-1.idx"
            f.write_text("x")
            os.chmod(f, stat.S_IREAD)                    # as git leaves its objects
            update.remove_tree(Path(t) / "update-src")
            self.assertFalse((Path(t) / "update-src").exists())


class Installed(Repo):
    def setUp(self):
        super().setUp()
        self.inst = Path(self.tmp.name) / "installed"
        self.inst.mkdir()
        _ = update.git(["rev-parse", "HEAD"], cwd=self.work)[1]
        self.commit = _
        (self.inst / "INSTALL.json").write_text(json.dumps({"repo": str(self.origin), "branch": "main", "commit": _}))

    def test_where_from_reads_the_record_and_strips_credentials(self):
        (self.inst / "INSTALL.json").write_text(json.dumps({"repo": "https://me:secret@github.com/x/y.git", "branch": "b", "commit": "c"}))
        w = update.where_from(self.inst)
        self.assertEqual(w["repo"], "https://github.com/x/y.git")
        self.assertNotIn("secret", json.dumps(w))

    def test_a_copy_without_a_record_says_so(self):
        (self.inst / "INSTALL.json").unlink()
        with self.assertRaises(Problem) as e:
            update.where_from(self.inst)
        self.assertEqual(e.exception.code, "no_source")

    def test_installed_update_clones_and_starts_the_helper_after_this_command(self):
        self.push_more()
        for d in ("cache", "setup"):
            (self.inst / d).mkdir(exist_ok=True)
        (self.other / "setup").mkdir(exist_ok=True)
        (self.other / "setup" / "install-windows.ps1").write_text("# installer")
        git("add", ".", cwd=self.other)
        git("commit", "-m", "installer", cwd=self.other)
        git("push", "origin", "HEAD:main", cwd=self.other)
        cache = self.inst / "cache"
        with mock.patch.object(update, "ROOT", self.inst), mock.patch.object(update, "INSTALL_FILE", self.inst / "INSTALL.json"), \
                mock.patch.object(update, "CLONE_DIR", cache / "update-src"), mock.patch.object(update, "RESULT_FILE", cache / "r.json"), \
                mock.patch.object(update, "LOG_FILE", cache / "l.log"), mock.patch.object(update.sys, "platform", "win32"), \
                mock.patch.object(update, "spawn_detached") as popen:
            data, text = update.update()
        self.assertEqual(data["updated"], "pending")
        self.assertTrue((cache / "update-src" / "setup" / "install-windows.ps1").is_file())
        args = popen.call_args[0][0]
        self.assertIn("-WaitFor", args)
        self.assertEqual(args[args.index("-Installer") + 1], str(cache / "update-src" / "setup" / "install-windows.ps1"))
        self.assertEqual(args[args.index("-Dir") + 1], str(self.inst))
        self.assertTrue((cache / "update-helper.ps1").is_file())
        self.assertEqual(data["commit"], update.git(["rev-parse", "HEAD"], cwd=cache / "update-src")[1])

    def test_on_linux_an_installed_copy_is_pointed_to_git(self):
        self.push_more()
        with mock.patch.object(update, "ROOT", self.inst), mock.patch.object(update.sys, "platform", "linux"):
            with self.assertRaises(Problem) as e:
                update.update()
        self.assertEqual(e.exception.info["step"], "platform")

    def test_status(self):
        cache = self.inst / "cache"
        cache.mkdir()
        with mock.patch.object(update, "RESULT_FILE", cache / "r.json"):
            self.assertIsNone(update.status())
            (cache / "r.json").write_text(json.dumps({"ok": True, "commit": "abc"}))
            self.assertTrue(update.status()["ok"])


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class Helper(unittest.TestCase):
    def test_a_spawned_helper_outlives_the_process_that_started_it(self):
        import time
        with tempfile.TemporaryDirectory() as t:
            mark = Path(t) / "alive.txt"
            ps = "Start-Sleep 4; 'ok' | Set-Content '%s'" % mark
            code = "import sys; sys.path.insert(0, %r); from workbench import update; update.spawn_detached(['powershell', '-NoProfile', '-Command', %r])" % (
                str(Path(__file__).resolve().parent.parent), ps)
            subprocess.run([sys.executable, "-c", code], check=True, timeout=60)      # that python has ended by now
            self.assertFalse(mark.exists())
            for _ in range(40):
                if mark.exists():
                    break
                time.sleep(0.5)
            self.assertTrue(mark.exists(), "the helper did not survive the end of the command that started it")

    def run_helper(self, installer_body, wait_for):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "helper.ps1").write_text(update.HELPER, encoding="utf-8-sig")
            (t / "installer.ps1").write_text("param([string]$InstallDir, [switch]$Apply, [switch]$NoPrompt)\n" + installer_body, encoding="utf-8")
            (t / "clone").mkdir()
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(t / "helper.ps1"), "-WaitFor", wait_for,
                                "-Installer", str(t / "installer.ps1"), "-Dir", str(t / "dir"), "-Clone", str(t / "clone"), "-Result", str(t / "r.json"),
                                "-Log", str(t / "l.log"), "-Commit", "abc123", "-Branch", "main"], capture_output=True, text=True, timeout=120)
            res = json.loads((t / "r.json").read_text(encoding="utf-8-sig")) if (t / "r.json").exists() else None
            return r, res, (t / "clone").exists(), (t / "l.log").read_text(encoding="utf-8-sig") if (t / "l.log").exists() else ""

    def test_helper_runs_the_installer_after_the_waited_for_processes_and_reports(self):
        # two process ids that are gone (the format is "id,id" as update.py passes it); the installer is told the folder and -Apply -NoPrompt
        r, res, clone_left, log = self.run_helper('Write-Output "dir=$InstallDir apply=$Apply noprompt=$NoPrompt"\nexit 0', "999999,999998")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(res["ok"], res)
        self.assertEqual((res["commit"], res["branch"]), ("abc123", "main"))
        self.assertIn("apply=True noprompt=True", log)
        self.assertFalse(clone_left)                    # the downloaded copy is removed afterwards

    def test_a_failing_installer_is_reported_as_not_ok(self):
        r, res, clone_left, log = self.run_helper('Write-Output "disk full"\nexit 3', "999999")
        self.assertFalse(res["ok"])
        self.assertIn("disk full", res["error"])


if __name__ == "__main__":
    unittest.main()
