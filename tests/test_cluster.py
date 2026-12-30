"""Choosing a machine from Muster's facts, remembering answers, and timing cards, all on pretend machines."""
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("WORKBENCH_MUSTER", "/nonexistent")   # tests never talk to the real cluster

from workbench import bench, cluster, plan
from workbench.common import Problem

CAT = {"models": {}, "kinds": {}}
MODELS = {"image": [{"name": "sd15", "gpu_mb": 3000, "rank": 1}, {"name": "sdxl", "gpu_mb": 7000, "rank": 2}],
          "vision": [{"name": "vl7", "gpu_mb": 6000, "rank": 1}],
          "text": [{"name": "q4", "gpu_mb": 3000, "rank": 1}]}


def gpu(name, mb, flagged=False):
    return {"name": name, "mem_mb": mb, "driver": "x", "flagged": flagged}


def machine(node, cards, online=True, prio=0, local=False):
    return {"node": node, "local": local, "online": online, "ram_mb": 64000, "prio": prio,
            "cards": [{"name": n, "mb": mb, **({"flagged": True} if f else {})} for n, mb, f in cards]}


def ranked(jobs, machines, results=None):
    with mock.patch.object(plan, "models_from", return_value=MODELS):
        return cluster.options(CAT, jobs, machines, results or {})


TWO = [("Quadro M2000", 4096, False), ("Quadro P4000", 8192, False)]
ONE = [("Radeon RX 580", 8192, False)]


class Profiles(unittest.TestCase):
    def test_only_nvidia_and_amd_cards_with_known_memory_count(self):
        profile = {"gpus": [gpu("Quadro P4000", 8192), gpu("Intel UHD Graphics 630", 2630), gpu("Matrox G200eR2", 200201),
                            gpu("AMD [Radeon] FirePro V5900", None), gpu("AMD Radeon RX 580", 8192, flagged=True)]}
        got = cluster.cards_of(profile)
        self.assertEqual([c["name"] for c in got], ["Quadro P4000", "AMD Radeon RX 580"])
        self.assertEqual([c["flagged"] for c in got], [False, True])

    def test_a_flag_limited_to_a_kind_of_job_is_kept_per_card(self):
        # the shape Muster gives: the card's own `flagged` stays False; the flag is in the profile's list; `gpu` counts every entry, built-in graphics too
        profile = {"gpus": [gpu("Intel Graphics", 2000), gpu("AMD Radeon RX 580", 8192), gpu("Quadro P4000", 8192)],
                   "flags": [{"id": "f1", "gpu": 1, "for": ["image", "video"], "reason": "hangs"}]}
        got = {c["name"]: c for c in cluster.cards_of(profile)}
        self.assertEqual((got["AMD Radeon RX 580"]["flagged"], got["AMD Radeon RX 580"]["flagged_for"]), (False, ["image", "video"]))
        self.assertEqual((got["Quadro P4000"]["flagged"], got["Quadro P4000"]["flagged_for"]), (False, []))

    def test_a_flag_without_a_kind_or_a_card_number_covers_everything(self):
        profile = {"gpus": [gpu("AMD Radeon RX 580", 8192), gpu("Quadro P4000", 8192)],
                   "flags": [{"id": "f1", "gpu": 0, "reason": "x"}, {"id": "f2", "for": ["text"], "reason": "y"}]}
        got = {c["name"]: c for c in cluster.cards_of(profile)}
        self.assertTrue(got["AMD Radeon RX 580"]["flagged"])
        self.assertFalse(got["Quadro P4000"]["flagged"])
        self.assertEqual(got["Quadro P4000"]["flagged_for"], ["text"])               # the machine-wide flag limited to text reaches every card

    def test_a_machine_flagged_for_images_still_takes_text_but_not_images(self):
        m = machine("w", [("RX", 8192, False)])
        m["cards"][0]["flagged_for"] = ["image"]
        r = ranked(["image", "text"], [m])
        jobs = {j["job"]: j["action"] for j in r[0]["plan"]["jobs"]}
        self.assertEqual(jobs, {"image": "impossible", "text": "start"})

    def test_remote_machine_fields(self):
        m = cluster.remote({"name": "w", "online": False, "ram_mb": 1000, "wol": "no", "gpus": [gpu("Quadro P4000", 8192)]})
        self.assertEqual((m["node"], m["online"], m["wake"], len(m["cards"])), ("w", False, False, 1))


class Ranking(unittest.TestCase):
    def test_the_machine_that_runs_everything_at_once_wins(self):
        r = ranked(["image", "vision"], [machine("one", ONE), machine("two", TWO)])
        self.assertEqual([o["node"] for o in r], ["two", "one"])
        self.assertTrue(r[0]["plan"]["concurrent"])
        self.assertFalse(r[1]["plan"]["concurrent"])

    def test_a_flagged_card_does_not_count(self):
        r = ranked(["image"], [machine("bad", [("RX", 8192, True)]), machine("ok", [("RX", 4096, False)])])
        self.assertEqual(r[0]["node"], "ok")
        self.assertEqual(r[1]["plan"]["jobs"][0]["action"], "impossible")

    def test_equal_machines_prefer_one_that_is_on(self):
        r = ranked(["text"], [machine("off", ONE, online=False), machine("on", ONE)])
        self.assertEqual(r[0]["node"], "on")

    def test_a_measured_faster_card_wins_a_tie(self):
        slow, fast = machine("slow", [("Card A", 8192, False)]), machine("fast", [("Card B", 8192, False)])
        results = {"Card B": {"image": {"score": 3.0}}, "Card A": {"image": {"score": 1.0}}}
        self.assertEqual(ranked(["image"], [slow, fast], results)[0]["node"], "fast")


class Choosing(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.object(cluster, "ANSWERS", Path(folder.name) / "answers.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sleeper = machine("big", TWO, online=False)
        self.awake = machine("small", ONE)

    def choose(self, jobs=("image", "vision")):
        return cluster.choose(ranked(list(jobs), [self.sleeper, self.awake]), list(jobs))

    def test_a_sleeping_best_machine_is_a_question_and_the_awake_one_is_used_meanwhile(self):
        pick, question = self.choose()
        self.assertEqual(pick["node"], "small")
        self.assertIn("Wake big", question["text"])
        self.assertEqual([o["value"] for o in question["options"]], ["big", "small"])

    def test_the_answer_is_remembered(self):
        _, question = self.choose()
        cluster.answer(question["id"], "big")
        pick, again = self.choose()
        self.assertEqual((pick["node"], again), ("big", None))

    def test_no_question_when_the_awake_machine_does_as_well(self):
        pick, question = self.choose(("text",))
        self.assertIsNone(question)
        self.assertEqual(pick["node"], "small")

    def test_nothing_usable_is_an_error(self):
        with self.assertRaises(Problem):
            cluster.choose([], ["image"])


class FakeServer:
    """Answers the image and chat calls; each call takes `seconds` on the pretend clock."""
    def __init__(self, seconds):
        self.now, self.seconds, self.calls = 0.0, seconds, []

    def clock(self):
        return self.now

    def sleep(self, n):
        self.now += n

    def opener(self, request, timeout=0):
        url = request if isinstance(request, str) else request.full_url
        self.calls.append(url)
        if url.endswith("/img_gen"):
            body = {"poll_url": "/sdcpp/v1/jobs/1"}
        elif "/jobs/" in url:
            self.now += self.seconds
            body = {"status": "completed"}
        else:
            self.now += self.seconds
            body = {"usage": {"completion_tokens": 64}}
        return io.BytesIO(json.dumps(body).encode())


class Measuring(unittest.TestCase):
    def test_image_score_is_steps_per_second(self):
        fake = FakeServer(4.0)
        score = bench.measure("image", "http://x", fake.opener, fake.clock, fake.sleep)
        self.assertAlmostEqual(score, 8 / 4.5, places=2)   # 8 steps; 4 s of work and one 0.5 s poll
        self.assertEqual(fake.calls.count("http://x/sdcpp/v1/img_gen"), 2)   # a warm-up, then the timed run

    def test_text_score_is_tokens_per_second(self):
        fake = FakeServer(2.0)
        self.assertAlmostEqual(bench.measure("text", "http://x", fake.opener, fake.clock, fake.sleep), 32.0)

    def test_a_card_that_never_finishes_is_given_up_on(self):
        fake = FakeServer(1.0)
        original = fake.opener

        def stuck(request, timeout=0):
            url = request if isinstance(request, str) else request.full_url
            if "/jobs/" in url:
                fake.now += 10
                return io.BytesIO(json.dumps({"status": "running"}).encode())
            return original(request, timeout)
        with self.assertRaises(Problem) as caught:
            bench.measure("image", "http://x", stuck, fake.clock, fake.sleep, limit=60)
        self.assertIn("longer than 60 s", str(caught.exception))

    def test_a_job_with_no_benchmark_is_refused(self):
        with self.assertRaises(Problem):
            bench.measure("music", "http://x", lambda *a, **k: None)

    def test_results_are_kept_by_card_name(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(bench, "FILE", Path(folder) / "b.json"):
            bench.record("Quadro P4000", "image", "sd15", 2.5)
            self.assertEqual(bench.speeds("Quadro P4000"), {"image": 2.5})
            self.assertEqual(bench.speeds("Quadro M2000"), {})


def decide(jobs, machines, results=None, running_there=None, running_here=None):
    with mock.patch.object(plan, "models_from", return_value=MODELS):
        return cluster.assign(CAT, jobs, machines, results or {}, {}, running_here or [], running_there or {})


class Assigning(unittest.TestCase):
    SERVER1 = machine("server1", TWO)
    SERVER2 = machine("server2", ONE)

    def nodes(self, answer):
        return {p["node"]: p["jobs"] for p in answer["parts"]}

    def test_both_jobs_go_to_the_machine_that_runs_them_at_once(self):
        answer = decide(["image", "vision"], [self.SERVER2, self.SERVER1])
        self.assertEqual(self.nodes(answer), {"server1": ["image", "vision"]})

    def test_a_tie_goes_to_the_machine_with_room_for_the_next_job(self):
        # vision alone fits either 8 GB card; the two-card machine could also take a picture maker beside it
        answer = decide(["vision"], [self.SERVER2, self.SERVER1])
        self.assertEqual(list(self.nodes(answer)), ["server1"])

    def test_with_no_measurements_a_single_computer_that_does_everything_is_kept(self):
        answer = decide(["image", "vision"], [self.SERVER1, self.SERVER2])
        self.assertFalse(answer["split"])

    def test_a_clearly_faster_card_elsewhere_makes_a_split(self):
        speeds = {"server1/Quadro M2000": {"image": {"score": 0.2}}, "server1/Quadro P4000": {"vision": {"score": 30}},
                  "server2/Radeon RX 580": {"image": {"score": 2.0}, "vision": {"score": 1.0}}}
        models = {"image": [{"name": "sd15", "gpu_mb": 3000, "rank": 1}], "vision": MODELS["vision"], "text": MODELS["text"]}
        with mock.patch.object(plan, "models_from", return_value=models):
            answer = cluster.assign(CAT, ["image", "vision"], [self.SERVER1, self.SERVER2], speeds, {}, [], {})
        self.assertTrue(answer["split"])
        self.assertEqual(self.nodes(answer), {"server2": ["image"], "server1": ["vision"]})
        self.assertTrue(any("2" in line and "server2" in line for line in answer["why"]))

    def test_a_card_that_is_only_a_little_faster_does_not_split(self):
        speeds = {"server1/Quadro M2000": {"image": {"score": 1.0}}, "server1/Quadro P4000": {"vision": {"score": 30}},
                  "server2/Radeon RX 580": {"image": {"score": 1.2}, "vision": {"score": 1.0}}}
        models = {"image": [{"name": "sd15", "gpu_mb": 3000, "rank": 1}], "vision": MODELS["vision"], "text": MODELS["text"]}
        with mock.patch.object(plan, "models_from", return_value=models):
            answer = cluster.assign(CAT, ["image", "vision"], [self.SERVER1, self.SERVER2], speeds, {}, [], {})
        self.assertFalse(answer["split"])

    def test_a_later_job_joins_an_open_session_elsewhere_instead_of_evicting_it(self):
        # vision runs on the one-card machine; asking for a picture maker too puts it on the two-card machine
        vision = {"kind": "vision", "model": "vl7", "cards": [0]}
        answer = decide(["image", "vision"], [self.SERVER2, self.SERVER1], running_there={"server2": [vision]})
        parts = self.nodes(answer)
        self.assertEqual(parts["server1"], ["image"])
        self.assertEqual(parts["server2"], ["vision"])

    def test_a_tighter_fit_wins_over_a_bigger_free_card_unless_the_big_one_is_clearly_faster(self):
        # sd15 needs about 3 GB: it goes on the 4 GB card and leaves the 8 GB card free
        small, big = {"name": "small", "mb": 4096}, {"name": "big", "mb": 8192}
        models = {"image": [{"name": "sd15", "gpu_mb": 3000, "rank": 1}]}
        for speeds, expect in (({}, 0), ({"small": 1.0, "big": 1.1}, 0), ({"small": 1.0, "big": 2.0}, 1)):
            cards = [{**small, "speed": {"image": speeds.get("small", 0)}}, {**big, "speed": {"image": speeds.get("big", 0)}}]
            self.assertEqual(plan.plan(["image"], cards, [], models)["jobs"][0]["cards"], [expect], speeds)

    def test_the_local_computer_answers_when_nothing_else_is_better(self):
        local = machine("this computer", [("GeForce", 8192, False)], local=True)
        self.assertTrue(decide(["image"], [local])["local"])


class CardNames(unittest.TestCase):
    def test_a_servers_short_card_name_is_matched_to_the_profiles_name(self):
        m = machine("server2", [("Advanced Micro Devices, Inc. [AMD/ATI] Ellesmere [Radeon RX 580]", 8192, False)])
        self.assertEqual(cluster.profile_card(m, 0, "AMD"), "Advanced Micro Devices, Inc. [AMD/ATI] Ellesmere [Radeon RX 580]")

    def test_two_cards_are_told_apart_by_position_then_by_name(self):
        m = machine("server1", TWO)
        self.assertEqual(cluster.profile_card(m, 1, "Quadro P4000"), "Quadro P4000")
        self.assertEqual(cluster.profile_card(m, 0, "Quadro P4000"), "Quadro P4000")   # the position is wrong: the name decides

    def test_an_unknown_card_keeps_the_servers_name(self):
        self.assertEqual(cluster.profile_card(machine("x", TWO), 0, "Mystery"), "Mystery")


class Silence(unittest.TestCase):
    """Muster printing nothing says why, in words."""

    def ask(self, code, stderr):
        done = mock.Mock(stdout="", stderr=stderr, returncode=code)
        with mock.patch.object(cluster, "muster_command", return_value="muster"), \
                mock.patch.object(cluster.subprocess, "run", return_value=done), self.assertRaises(Problem) as raised:
            cluster.call("status")
        return str(raised.exception)

    def test_gateway_that_cannot_be_reached(self):
        said = self.ask(255, "ssh: connect to host 10.0.0.2 port 22: Connection timed out\n")
        self.assertIn("gateway can't be reached", said)
        self.assertIn("Connection timed out", said)
        self.assertNotIn("Expecting value", said)

    def test_any_other_silence(self):
        self.assertEqual(self.ask(1, ""), "muster status gave no answer: it ended with code 1")


if __name__ == "__main__":
    unittest.main()
