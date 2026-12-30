import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from workbench import errors, plan
from workbench.common import Problem

ROOT = Path(__file__).resolve().parent.parent


class Registry(unittest.TestCase):
    def test_every_code_has_all_parts(self):
        for code, c in errors.CODES.items():
            self.assertTrue(c["meaning"] and c["program"], code)
            self.assertIsInstance(c["fields"], list, code)

    def test_unknown_code_is_refused(self):
        with self.assertRaises(ValueError):
            Problem("x", code="made_up")
        self.assertEqual(Problem("x", code="too_small").code, "too_small")
        self.assertIsNone(Problem("x").code)

    def test_api_md_lists_exactly_these_codes(self):
        text = (ROOT / "API.md").read_text(encoding="utf-8")
        section = text[text.index("## When a computer cannot do a job"):]
        listed = set(re.findall(r"^\| `([a-z_]+)` \|", section, re.M))
        self.assertEqual(listed, set(errors.CODES))

    def test_codes_written_in_the_source_are_registered(self):
        used = set()
        for path in (ROOT / "workbench").glob("*.py"):
            used |= set(re.findall(r'code="([a-z_]+)"', path.read_text(encoding="utf-8")))
        used |= set(re.findall(r'return \("([a-z_]+)", ', (ROOT / "workbench" / "plan.py").read_text(encoding="utf-8")))
        self.assertTrue(used)
        self.assertEqual(used - set(errors.CODES), set())
        self.assertEqual(set(errors.CODES) - used, set(), "a registered code nothing raises")


if __name__ == "__main__":
    unittest.main()
