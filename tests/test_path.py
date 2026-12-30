"""The PATH edit, on made-up values:  python -m unittest discover tests"""
import sys
import unittest

from workbench import system

OURS = r"E:\My Projects\Workbench\bin"


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class UserPath(unittest.TestCase):
    def test_adding_keeps_the_rest_and_adds_once(self):
        before = r"%USERPROFILE%\tools;C:\Other"
        after = system.edit_path(before, OURS, True)
        self.assertEqual(after, before + ";" + OURS)
        self.assertEqual(system.edit_path(after, OURS + "\\", True), after)

    def test_removing_takes_only_ours(self):
        self.assertEqual(system.edit_path(rf"C:\a;{OURS.lower()};C:\b", OURS, False), r"C:\a;C:\b")
        self.assertEqual(system.edit_path(r"C:\a;;C:\b", OURS, False), r"C:\a;;C:\b")

    def test_an_empty_path(self):
        self.assertEqual(system.edit_path("", OURS, True), OURS)


if __name__ == "__main__":
    unittest.main()
