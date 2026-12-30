"""Which job goes on which card, on pretend hardware."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import plan
from workbench.common import Problem

SMALL, BIG = {"name": "M2000", "mb": 4096}, {"name": "P4000", "mb": 8192}
MODELS = {"image": [{"name": "sd15", "gpu_mb": 3000, "rank": 1}, {"name": "sdxl", "gpu_mb": 7000, "rank": 2}],
          "vision": [{"name": "vl7", "gpu_mb": 6000, "rank": 1}],
          "text": [{"name": "q4", "gpu_mb": 3000, "rank": 1}, {"name": "q9", "gpu_mb": 6500, "rank": 2}]}


def by_job(result):
    return {j["job"]: j for j in result["jobs"]}


def server(kind, model, cards):
    return {"kind": kind, "model": model, "cards": cards}


class Staging(unittest.TestCase):
    def test_two_jobs_two_cards_run_together(self):
        r = by_job(plan.plan(["image", "text"], [SMALL, BIG], [], MODELS))
        self.assertEqual((r["image"]["model"], r["image"]["cards"]), ("sdxl", [1]))
        self.assertEqual((r["text"]["model"], r["text"]["cards"]), ("q4", [0]))

    def test_the_layout_that_fits_everything_wins_over_the_best_model(self):
        r = plan.plan(["image", "vision"], [SMALL, BIG], [], MODELS)
        got = by_job(r)
        self.assertTrue(r["concurrent"])
        self.assertEqual((got["vision"]["cards"], got["image"]["model"], got["image"]["cards"]), ([1], "sd15", [0]))

    def test_one_card_means_one_at_a_time_and_says_why(self):
        r = plan.plan(["image", "text"], [BIG], [], MODELS)
        got = by_job(r)
        self.assertFalse(r["concurrent"])
        self.assertEqual(r["mode"], "one_at_a_time")
        self.assertEqual(got["image"]["action"], "start")
        self.assertEqual(got["text"]["action"], "deferred")
        self.assertIn("P4000", got["text"]["reason"])
        self.assertIn("workbench use text", got["text"]["reason"])

    def test_the_first_job_named_gets_the_card(self):
        got = by_job(plan.plan(["text", "image"], [BIG], [], MODELS))
        self.assertEqual((got["text"]["action"], got["image"]["action"]), ("start", "deferred"))

    def test_a_running_vision_server_serves_a_text_job(self):
        r = plan.plan(["text"], [SMALL, BIG], [server("vision", "vl7", [1])], MODELS)
        self.assertEqual(r["jobs"][0]["action"], "reuse")
        self.assertEqual(r["jobs"][0]["model"], "vl7")

    def test_a_text_server_does_not_serve_a_vision_job(self):
        r = plan.plan(["vision"], [SMALL, BIG], [server("text", "q4", [0])], MODELS)
        self.assertEqual((r["jobs"][0]["action"], r["jobs"][0]["cards"]), ("start", [1]))

    def test_nothing_is_stopped_without_swap(self):
        r = plan.plan(["text"], [BIG], [server("image", "sdxl", [0])], MODELS)
        self.assertEqual((r["jobs"][0]["action"], r["stop"]), ("deferred", []))

    def test_swap_stops_what_holds_the_card(self):
        r = plan.plan(["text"], [BIG], [server("image", "sdxl", [0])], MODELS, swap=True)
        self.assertEqual(r["jobs"][0]["action"], "start")
        self.assertEqual(r["stop"], [{"model": "sdxl", "kind": "image"}])

    def test_swap_prefers_a_free_card_to_stopping_anything(self):
        r = plan.plan(["text"], [SMALL, BIG], [server("image", "sdxl", [1])], MODELS, swap=True)
        self.assertEqual((r["jobs"][0]["cards"], r["stop"]), ([0], []))

    def test_swap_stops_only_what_is_needed(self):
        running = [server("text", "q4", [0]), server("image", "sdxl", [1])]
        r = plan.plan(["vision"], [SMALL, BIG], running, MODELS, swap=True)
        self.assertEqual(r["jobs"][0]["cards"], [1])
        self.assertEqual(r["stop"], [{"model": "sdxl", "kind": "image"}])

    def test_a_server_that_is_asked_for_is_never_stopped(self):
        running = [server("vision", "vl7", [0])]
        r = plan.plan(["vision", "image"], [BIG], running, MODELS, swap=True)
        self.assertEqual(by_job(r)["vision"]["action"], "reuse")
        self.assertEqual(r["stop"], [])
        self.assertEqual(by_job(r)["image"]["action"], "deferred")

    def test_a_flagged_card_is_not_used(self):
        r = plan.plan(["image"], [{**BIG, "flagged": True}, SMALL], [], MODELS)
        self.assertEqual((r["jobs"][0]["model"], r["jobs"][0]["cards"]), ("sd15", [1]))

    def test_a_model_too_big_for_every_card_is_impossible(self):
        r = plan.plan(["vision"], [SMALL], [], MODELS)
        self.assertEqual(r["jobs"][0]["action"], "impossible")
        self.assertIn("fits any", r["jobs"][0]["reason"])

    def test_nothing_installed_is_impossible(self):
        r = plan.plan(["music"], [BIG], [], MODELS)
        self.assertIn("music", r["jobs"][0]["reason"])

    def test_only_flagged_cards_say_so(self):
        r = plan.plan(["image"], [{**BIG, "flagged": True}], [], MODELS)
        self.assertIn("flagged", r["jobs"][0]["reason"])

    def test_unknown_job_is_refused(self):
        with self.assertRaises(Problem):
            plan.plan(["judge"], [BIG], [], MODELS)

    def test_the_same_job_twice_counts_once(self):
        self.assertEqual(len(plan.plan(["image", "image"], [BIG], [], MODELS)["jobs"]), 1)


class Explaining(unittest.TestCase):
    CAT = {"models": {"small": {"kind": "image", "gpu_mb": 4000, "ram_mb": 8000, "rank": 1},
                      "big": {"kind": "image", "gpu_mb": 12000, "ram_mb": 8000, "rank": 2},
                      "huge-ram": {"kind": "vision", "gpu_mb": 3000, "ram_mb": 64000, "rank": 1}}}

    def why(self, cards, job="image", ram=16000, pin=None):
        return plan.explain(self.CAT, job, cards, ram, pin)

    def test_no_card_says_so_and_offers_the_processor(self):
        code, text, _ = self.why([])
        self.assertEqual(code, "no_card")
        self.assertIn("--cpu", text)

    def test_a_small_card_is_told_how_much_is_needed(self):
        code, text, facts = self.why([{"name": "MX330", "mb": 2048}])
        self.assertEqual((code, facts["needs_mb"], facts["have_mb"]), ("too_small", 4000, 2048))
        self.assertIn("4 GB", text)
        self.assertIn("2 GB", text)

    def test_a_pinned_model_too_big_names_itself(self):
        code, text, _ = self.why([{"name": "P4000", "mb": 8192}], pin="big")
        self.assertEqual(code, "too_small")
        self.assertTrue(text.startswith("big needs"))

    def test_a_card_that_fits_but_nothing_installed_says_what_to_install(self):
        code, text, facts = self.why([{"name": "P4000", "mb": 8192}])
        self.assertEqual((code, facts["suggest"]), ("not_installed", "small"))
        self.assertIn("workbench install small", text)

    def test_all_cards_flagged_is_its_own_reason(self):
        self.assertEqual(self.why([{"name": "RX", "mb": 8192, "flagged": True}])[0], "flagged")

    def test_a_card_flagged_for_images_is_still_used_for_other_jobs(self):
        card = {**BIG, "flagged_for": ["image"]}
        r = by_job(plan.plan(["image", "text"], [card], [], MODELS))
        self.assertEqual(r["image"]["action"], "impossible")
        self.assertIn("flagged", r["image"]["reason"])
        self.assertEqual((r["text"]["action"], r["text"]["cards"]), ("start", [0]))         # text and vision are fine on it
        self.assertEqual(by_job(plan.plan(["vision"], [card], [], MODELS))["vision"]["action"], "start")

    def test_images_go_to_the_other_card_when_one_is_flagged_for_them(self):
        r = by_job(plan.plan(["image"], [{**BIG, "flagged_for": ["image"]}, SMALL], [], MODELS))
        self.assertEqual((r["image"]["model"], r["image"]["cards"]), ("sd15", [1]))

    def test_explain_says_for_which_job_the_cards_are_flagged(self):
        code, text, _ = self.why([{**BIG, "flagged_for": ["image"]}], job="image")
        self.assertEqual(code, "flagged")
        self.assertIn("for image", text)
        self.assertNotEqual(self.why([{**BIG, "flagged_for": ["image"]}], job="text")[0], "flagged")

    def test_too_little_ram_counts_as_too_small(self):
        self.assertEqual(self.why([{"name": "P4000", "mb": 8192}], job="vision", ram=8000)[0], "too_small")


if __name__ == "__main__":
    unittest.main()
