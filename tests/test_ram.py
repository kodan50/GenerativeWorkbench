"""The RAM suggestions for computers of different sizes."""
import unittest

from workbench import ram
from workbench.common import Problem


class Presets(unittest.TestCase):
    def amounts(self, total):
        return [gb for gb, _ in ram.presets(total)]

    def test_common_sizes(self):
        self.assertEqual(self.amounts(8), [None, 2])
        self.assertEqual(self.amounts(16), [None, 8, 4])
        self.assertEqual(self.amounts(32), [None, 16, 8, 26])
        self.assertEqual(self.amounts(128), [None, 64, 32, 122])

    def test_very_little_ram(self):
        self.assertEqual(self.amounts(6), [None])

    def test_custom_amounts_stay_possible(self):
        self.assertEqual(ram.check(20, 32), 20)
        for wrong in (0, 31, 64):
            with self.assertRaises(Problem):
                ram.check(wrong, 32)


if __name__ == "__main__":
    unittest.main()
