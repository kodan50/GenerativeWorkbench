"""The setup check notices what is missing (Windows, by pointing it at an empty system folder)."""
import os
import sys
import tempfile
import unittest
from unittest import mock


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class SetupCheck(unittest.TestCase):
    def test_reports_and_offers_what_is_missing(self):
        from workbench import menu, system
        said = []
        with tempfile.TemporaryDirectory() as empty, mock.patch.dict(os.environ, {"SystemRoot": empty}), \
                mock.patch.object(menu, "say", said.append), mock.patch.object(menu, "ask", return_value="n"), \
                mock.patch.object(system, "install_package") as install:
            missing = system.missing_requirements()
            self.assertFalse(menu.setup())
        self.assertEqual([package for _, package in missing], ["Microsoft.VCRedist.2015+.x64", None])
        self.assertIn("Still missing", said[-1])
        install.assert_not_called()   # answering no installs nothing


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class InstallerFolderCheck(unittest.TestCase):
    def plan(self, folder):
        import subprocess
        from pathlib import Path
        script = Path(__file__).resolve().parents[1] / "setup" / "install-windows.ps1"
        return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-InstallDir", folder, "-Preview", "-NoPrompt"],
                              capture_output=True, text=True, timeout=120)

    def test_a_folder_with_add_on_environments_is_still_ours(self):
        import os
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "Addons", "mediatriage"))
            r = self.plan(t)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("preview", r.stdout.lower())

    def test_somebody_elses_files_still_stop_it(self):
        import os
        with tempfile.TemporaryDirectory() as t:
            open(os.path.join(t, "holiday.jpg"), "w").close()
            r = self.plan(t)
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
