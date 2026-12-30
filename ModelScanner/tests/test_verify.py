import unittest

from lorainspect import verify


class Experiment(unittest.TestCase):
    def test_conditions(self):
        plan = verify.conditions("p", ["x", "X"], ["k"], "c")
        self.assertEqual([(r, t) for r, _, t in plan],
                         [("neutral", "p"), ("known", "p, k"),
                          ("candidate", "p, x"), ("control", "p, c")])

    def test_analysis_and_verdict(self):
        images = [{"role": role, "phrase": phrase, "seed": seed, "lora": on,
                   "image": (phrase, seed, on)}
                  for role, phrase in (("neutral", ""), ("candidate", "x"),
                                       ("control", "c"))
                  for seed in range(4) for on in (False, True)]

        def distance(_, other):
            phrase, _seed, on = other
            return 0.5 if phrase == "x" and on else 0.1

        result = verify.analyze(images, distance)
        candidate = next(a for a in result if a["phrase"] == "x")
        self.assertEqual(candidate["seeds_above_control"], 4)
        self.assertAlmostEqual(candidate["beyond_control"], 0.4)
        lines = verify.verdict(result)
        self.assertTrue(lines[0].startswith("INCONCLUSIVE"))
        self.assertIn("every seed", lines[1])


if __name__ == "__main__":
    unittest.main()
