"""The split trigger scan and the phrase search, with stand-ins for the graphics cards and the language model."""
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from workbench import triggerfarm
from workbench.common import ROOT

sys.path.append(str(ROOT / "ModelScanner" / "triggerscan"))
import farm  # noqa: E402
import phrases  # noqa: E402

FAKE = textwrap.dedent("""
    import json, pathlib, sys, time
    out = lambda m: print(json.dumps(m), flush=True)
    dies = "dies" in sys.argv
    asked = pathlib.Path(__file__).with_name("asked")   # the card that dies has been handed a batch
    out({"ready": "pretend card"})
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            break
        request = json.loads(line)
        if "put" in request:
            sys.stdin.buffer.read(request["size"])
            out({"ok": True})
        elif dies:
            asked.touch()
            break
        else:
            deadline = time.time() + 30
            while "beside-dying" in sys.argv and not asked.exists() and time.time() < deadline:
                time.sleep(0.01)
            out({"scores": {"score": [len(w) for w in request["words"]]}})
""")


class Splitting(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "fake.py").write_text(FAKE, encoding="utf-8")
        (self.folder / "a.safetensors").write_bytes(b"not really a LoRA")

    def farm(self, *kinds):
        specs = [{"name": k, "command": [sys.executable, str(self.folder / "fake.py"), k]} for k in kinds]
        found = farm.Farm(specs, "sd15", [], batch=3)
        self.addCleanup(found.close)
        return found

    def test_the_answers_come_back_in_the_order_of_the_words(self):
        words = [("x" * n) for n in range(1, 24)]
        scores = self.farm("one", "two").scan(self.folder / "a.safetensors", words)
        self.assertEqual(scores, {"score": list(range(1, 24))})

    def test_a_card_keeps_to_the_batches_it_has_had(self):
        found = self.farm("one", "two")
        keys = ["a", "b", "c", "d"]
        found.workers[0].had, found.workers[1].had = {"b"}, {"a"}
        todo = {0, 1, 2, 3}
        self.assertEqual(found.take(found.workers[0], todo, keys), 1)   # its own
        self.assertEqual(found.take(found.workers[0], todo, keys), 2)   # then one nobody has had
        self.assertEqual(found.take(found.workers[0], todo, keys), 3)
        self.assertEqual(found.take(found.workers[0], todo, keys), 0)   # and only then the other's

    def test_a_card_that_fails_is_left_out_and_its_words_go_to_another(self):
        words = [("x" * n) for n in range(1, 40)]
        # the working card waits, or it can finish every batch before the other has started
        found = self.farm("dies", "beside-dying")
        self.assertEqual(found.scan(self.folder / "a.safetensors", words), {"score": list(range(1, 40))})
        self.assertEqual([w.name.split()[0] for w in found.workers], ["beside-dying"])


class Phrases(unittest.TestCase):
    WORDS = ["oil", "painting", "battery", "horse"]

    def score_of(self, texts):
        value = {"oil": 1.0, "painting": 1.0, "battery": 0.5, "horse": 0.5,
                 "oil painting": 3.0, "battery horse": 2.0, "wild oil painting": 4.0}
        return {t: value.get(t, 0.0) for t in texts}

    def test_pairs_in_both_orders_and_longer_phrases_at_either_end(self):
        self.assertIn("painting oil", phrases.pairs(self.WORDS))
        self.assertEqual(phrases.grown(["oil painting"], ["oil", "wild"]), ["oil painting wild", "wild oil painting"])

    def test_near_copies_are_not_combined_and_do_not_fill_the_list(self):
        self.assertEqual(phrases.pairs(["stair", "staircase", "snow", "snowing"]),
                         ["stair snow", "stair snowing", "staircase snow", "staircase snowing",
                          "snow stair", "snow staircase", "snowing stair", "snowing staircase"])
        self.assertEqual(phrases.varied(["stone bridge", "bridges stone", "old bridge", "red bridge"], per_word=2),
                         ["stone bridge", "old bridge"])

    def test_without_a_language_model_the_report_says_nothing_was_checked(self):
        rows = phrases.search(self.WORDS, self.score_of, say=lambda _: None)
        self.assertEqual(rows[0]["phrase"], "oil painting")
        self.assertIn("nothing has checked", phrases.report(rows))

    def test_the_language_model_drops_what_is_not_a_phrase(self):
        def answer(url, prompt, tokens=1500, **settings):
            if "image style add-on" in prompt:
                return "1. Wild oil painting\n- a sentence that is far too long to keep\nword"
            lines = [l for l in prompt.splitlines() if l[:1].isdigit()]
            return "\n".join(f"{l.split('.')[0]} {'yes' if 'oil painting' in l else 'no'}" for l in lines)
        with mock.patch.object(phrases, "ask", answer):
            rows = phrases.search(self.WORDS, self.score_of, url="http://nowhere", say=lambda _: None)
        found = [r["phrase"] for r in rows]
        self.assertIn("wild oil painting", found)
        self.assertNotIn("battery horse", found)
        self.assertTrue(all(r["checked"] for r in rows))

    def test_word_fragments_are_not_joined_into_phrases(self):
        scored = []

        def answer(url, prompt, tokens=1500, **settings):
            if "image style add-on" in prompt:
                return ""
            lines = [l for l in prompt.splitlines() if l[:1].isdigit()]
            return "\n".join(f"{l.split('.')[0]} {'no' if 'stown' in l else 'yes'}" for l in lines)

        def score_of(texts):
            scored.extend(texts)
            return self.score_of(texts)

        with mock.patch.object(phrases, "ask", answer):
            phrases.search(["stown", *self.WORDS], score_of, url="http://nowhere", say=lambda _: None)
        self.assertTrue(scored)
        self.assertFalse([t for t in scored if "stown" in t])


class Computers(unittest.TestCase):
    def test_all_means_the_others_that_are_on_and_free(self):
        found = [{"node": "this computer", "local": True, "online": True},
                 {"node": "free", "local": False, "online": True, "claimed_by": None},
                 {"node": "off", "local": False, "online": False},
                 {"node": "held", "local": False, "online": True, "claimed_by": "someone"}]
        with mock.patch.object(triggerfarm.cluster, "machines", lambda: (found, "")):
            self.assertEqual(triggerfarm.names_for("this,all"), ["this", "free"])
        self.assertEqual(triggerfarm.names_for("a, b,a"), ["a", "b"])

    def test_a_computer_already_in_a_session_keeps_its_claim(self):
        calls = []
        with mock.patch.object(triggerfarm.remote, "sessions", lambda: {"busy": {}}), \
                mock.patch.object(triggerfarm.cluster, "call", lambda *a, **k: calls.append(a[:2]) or {"ok": True}), \
                mock.patch.object(triggerfarm, "set_up", lambda name, *_: [{"name": name}]), \
                mock.patch.object(triggerfarm.addons, "add"), mock.patch.object(triggerfarm.addons, "recall"), \
                mock.patch.object(triggerfarm.addons, "read", lambda *_: {}), \
                mock.patch.object(triggerfarm.addons, "_selected", lambda *_: ([], [])):
            with triggerfarm.workers("busy,free", [], "python") as specs:
                self.assertEqual([s["name"] for s in specs], ["busy", "free"])
        self.assertEqual(calls, [("wake", "free"), ("claim", "free"), ("release", "free")])

    def test_built_in_graphics_get_no_share(self):
        self.assertEqual(triggerfarm.card_names(["Intel(R) Iris(R) Xe Graphics", "NVIDIA GeForce GTX 970"]),
                         ["NVIDIA GeForce GTX 970"])


if __name__ == "__main__":
    unittest.main()
