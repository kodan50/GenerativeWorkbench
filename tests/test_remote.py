"""Running jobs on another machine through Muster: the whole flow with pretend ssh, Muster and tunnels."""
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("WORKBENCH_MUSTER", "/nonexistent")   # tests never talk to the real cluster
from workbench import bench, cluster, keepalive, plan, remote
from workbench.common import Problem

MODELS = {"image": [{"name": "sdxl", "gpu_mb": 7000, "rank": 2}], "vision": [{"name": "vl7", "gpu_mb": 3500, "rank": 1}]}
BIG = {"node": "big", "local": False, "online": True, "ram_mb": 64000, "prio": 0,
       "cards": [{"name": "Quadro M2000", "mb": 4096}, {"name": "Quadro P4000", "mb": 8192}]}
SERVERS = {"servers": [{"job": "image", "url": "http://127.0.0.1:8190", "model": "sdxl", "card_names": ["Quadro P4000"]},
                       {"job": "vision", "url": "http://127.0.0.1:8081", "model": "vl7", "card_names": ["Quadro M2000"]}],
           "concurrent": True, "waiting": []}


class Flow(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.calls, self.there, self.tunnels, self.closed = [], [], [], []
        self.claim_answer = {"ok": True}
        self.ensure_fails = False

        def call(*args, timeout=0, allow_failure=False):
            self.calls.append(args)
            if args[0] == "claim":
                return self.claim_answer
            return {"ok": True}

        def run_there(where, args, timeout=None):
            self.there.append(args)
            if args[0] == "ensure":
                if self.ensure_fails:
                    raise Problem("no card")
                return SERVERS
            if args[0] == "status":
                return {"ok": True, "running": [{"kind": s["job"], "url": s["url"], "model": s["model"]} for s in SERVERS["servers"]]}
            return {"ok": True}

        def open_tunnel(where, port, wait=15):
            self.tunnels.append(port)
            return {"port": port, "pid": 100 + port, "started_at": 1}

        patches = [mock.patch.object(remote, "SESSION", Path(folder.name) / "remote.json"),
                   mock.patch.object(remote, "LOG", Path(folder.name)),
                   mock.patch.object(cluster, "call", call), mock.patch.object(remote.cluster, "call", call),
                   mock.patch.object(cluster, "node_address", lambda n: ("me", "10.0.0.1")),
                   mock.patch.object(cluster, "machines", lambda skip=(): ([BIG], "")),
                   mock.patch.object(plan, "models_from", lambda cat, have, ram: MODELS),
                   mock.patch.object(bench, "load", lambda: {}),
                   mock.patch.object(remote, "deploy", lambda where: True),
                   mock.patch.object(remote, "allow_card", lambda where: None),
                   mock.patch.object(remote, "run_there", run_there),
                   mock.patch.object(remote, "open_tunnel", open_tunnel),
                   mock.patch.object(remote, "close", lambda record: self.closed.append(record["port"] if "port" in record else record["pid"])),
                   mock.patch.object(remote.system, "start_detached", lambda *a, **k: 999),
                   mock.patch.object(remote.system, "process_started_at", lambda pid: 1)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_the_card_is_allowed_before_anything_is_installed_over_there(self):
        order = []
        with mock.patch.object(remote, "allow_card", lambda where: order.append(len(self.there))):
            remote.start({}, ["image", "vision"])
        self.assertEqual(order, [0])

    def test_each_model_is_sent_before_it_is_installed_over_there(self):
        order = []
        with mock.patch.object(remote, "send_model", lambda cat, where, name, own_model=False: order.append((name, sum(a[0] == "install" for a in self.there)))):
            remote.start({}, ["image", "vision"])
        self.assertEqual(order, [("sdxl", 0), ("vl7", 1)])

    def test_start_claims_installs_ensures_and_tunnels_the_same_ports(self):
        session = remote.start({}, ["image", "vision"])
        claim = next(c for c in self.calls if c[0] == "claim")
        self.assertEqual(claim[claim.index("-j") + 1], "workbench-image-vision")   # no spaces
        self.assertEqual([a for a in self.there if a[0] == "install"], [["install", "sdxl"], ["install", "vl7"]])
        self.assertEqual(self.tunnels, [8190, 8081])
        self.assertEqual(session["node"], "big")
        self.assertEqual(remote.load()["keepalive"]["pid"], 999)

    def test_a_machine_that_cannot_be_claimed_is_reported_and_nothing_is_left(self):
        self.claim_answer = {"ok": False, "reason": "claimed", "holder": {"owner": "x@y", "job": "render"}}
        with self.assertRaises(Problem) as why:
            remote.start({}, ["image"])
        self.assertIn("render", str(why.exception))
        self.assertIsNone(remote.load())

    def test_a_failure_after_claiming_undoes_it(self):
        self.ensure_fails = True
        with self.assertRaises(Problem):
            remote.start({}, ["image", "vision"])
        self.assertIsNone(remote.load())
        self.assertIn(("release", "big"), self.calls)
        self.assertIn(["stop"], self.there)

    def test_asking_again_uses_the_same_session_and_may_swap(self):
        remote.start({}, ["image", "vision"])
        claims = len([c for c in self.calls if c[0] == "claim"])
        again = remote.start({}, ["image"])
        self.assertEqual(len([c for c in self.calls if c[0] == "claim"]), claims)   # no second claim
        self.assertEqual([a for a in self.there if a[0] == "ensure"][-1][:3], ["ensure", "--swap", "image"])
        self.assertEqual(again["node"], "big")
        self.assertEqual(self.tunnels, [8190, 8081])   # no tunnel was opened twice

    def test_a_new_model_asked_for_later_is_installed_over_there_first(self):
        remote.start({}, ["image"])
        MODELS["video"] = [{"name": "wan", "gpu_mb": 6000, "rank": 1}]
        try:
            remote.start({}, ["video"])
        finally:
            del MODELS["video"]
        order = [a[0] for a in self.there]
        self.assertIn(["install", "wan"], self.there)
        self.assertLess(self.there.index(["install", "wan"]), max(i for i, a in enumerate(self.there) if a[0] == "ensure"))

    def test_one_kind_can_be_stopped_while_the_session_stays(self):
        remote.start({}, ["image", "vision"])
        remote.stop_kind("vision")
        self.assertIn(["stop", "vision"], self.there)
        self.assertEqual([s["job"] for s in remote.load()["servers"]], ["image"])
        self.assertIsNotNone(remote.load())

    def test_stop_closes_tunnels_stops_servers_and_releases(self):
        remote.start({}, ["image", "vision"])
        done = remote.stop()
        self.assertEqual(done["problems"], [])
        self.assertIn(8190, self.closed)
        self.assertIn(("release", "big"), self.calls)
        self.assertIsNone(remote.load())
        self.assertIsNone(remote.stop())

    def test_a_sleeping_best_machine_asks_instead_of_waking_it(self):
        sleeper = {**BIG, "node": "sleeper", "online": False}
        small = {"node": "small", "local": False, "online": True, "ram_mb": 64000, "prio": 0, "cards": [{"name": "RX", "mb": 8192}]}
        with mock.patch.object(cluster, "machines", lambda skip=(): ([sleeper, small], "")), \
                mock.patch.object(cluster, "ANSWERS", Path(tempfile.mkdtemp()) / "a.json"):
            with self.assertRaises(Problem) as why:
                remote.start({}, ["image", "vision"])
        self.assertIn("Wake sleeper", str(why.exception))
        self.assertFalse([c for c in self.calls if c[0] in ("wake", "claim")])

    def test_own_files_are_copied_and_named_by_their_place_over_there(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "m.safetensors").write_bytes(b"x")
        with mock.patch.object(remote.sync, "model_file", return_value="/h/user-models/abc/m.safetensors") as model, \
                mock.patch.object(remote.sync, "lora_folder", return_value=("/h/user-loras", 1)):
            remote.start({"models": {"sdxl": {"kind": "image"}}}, ["sdxl", "vision"], model_file=str(folder / "m.safetensors"),
                         lora_dir=str(folder), extra="--offload-to-cpu")
        ensure = next(a for a in self.there if a[0] == "ensure")
        self.assertEqual(ensure[1:3], ["sdxl", "vision"])   # the model name is passed on, so it is the one used
        self.assertEqual(ensure[ensure.index("--model-file") + 1], "/h/user-models/abc/m.safetensors")
        self.assertEqual(ensure[ensure.index("--lora-dir") + 1], "/h/user-loras")
        self.assertIn("--extra=--offload-to-cpu", ensure)
        self.assertTrue(model.called)

    def test_a_file_that_is_not_there_is_refused_before_anything_is_claimed(self):
        with self.assertRaises(Problem):
            remote.start({}, ["image"], model_file="/no/such/file.safetensors")
        self.assertFalse([c for c in self.calls if c[0] == "claim"])

    def test_programs_and_the_reasoning_service_are_not_remote_yet(self):
        with self.assertRaises(Problem):
            remote.start({"models": {}}, ["koboldcpp"])

    def test_status_reports_the_tunnels(self):
        remote.start({}, ["image", "vision"])
        info = remote.status()
        self.assertEqual(info["tunnels_alive"], {"8190": True, "8081": True})
        self.assertTrue(info["keepalive_alive"])


class Package(unittest.TestCase):
    def test_unix_line_endings_and_runnable_scripts(self):
        data, digest = remote.package()
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            names = tar.getnames()
            self.assertIn("workbench.sh", names)
            self.assertEqual(tar.getmember("workbench.sh").mode, 0o755)
            self.assertNotIn(b"\r\n", tar.extractfile("workbench.sh").read())
            self.assertNotIn(b"\r\n", tar.extractfile("workbench/remote.py").read())
        self.assertEqual(remote.package()[1], digest)

    def test_no_downloads_or_models_are_sent(self):
        names = tarfile.open(fileobj=io.BytesIO(remote.package()[0])).getnames()
        self.assertFalse([n for n in names if n.split("/")[0] in ("cache", "engines", "models", "outputs", "logs", "run", "Creations")])


class KeepAlive(unittest.TestCase):
    def setUp(self):   # never touch the real session file
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.object(remote, "SESSION", Path(folder.name) / "remote.json")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_renews_until_the_session_ends(self):
        sessions = [{"node": "big"}, {"node": "big"}, None]
        renewed = []
        with mock.patch.object(remote, "mark_renewed", lambda ttl, node=None: renewed.append(ttl)):
            result = keepalive.loop("big", 900, pause=1, call=lambda *a, **k: {"ok": True}, sleep=lambda n: None,
                                    session=lambda node=None: sessions.pop(0), tick=1, clock=iter(range(0, 100)).__next__, repair=lambda node=None: [])
        self.assertEqual((result, renewed), ("session ended", [900, 900]))

    def test_checks_the_tunnels_often_and_renews_only_when_due(self):
        sessions = [{"node": "big"}] * 5 + [None]
        repairs, renewed, now = [], [], [0]

        def clock():
            return now[0]

        def sleep(n):
            now[0] += n
        with mock.patch.object(remote, "mark_renewed", lambda ttl, node=None: renewed.append(ttl)):
            keepalive.loop("big", 900, pause=300, call=lambda *a, **k: {"ok": True}, sleep=sleep, session=lambda node=None: sessions.pop(0),
                           tick=30, clock=clock, repair=lambda node=None: repairs.append(1) or [])
        self.assertEqual(len(repairs), 5)   # every 30 s
        self.assertEqual(renewed, [])      # 150 s have passed, the claim is renewed at 300 s

    def test_a_failing_repair_does_not_stop_the_renewals(self):
        sessions = [{"node": "big"}, None]
        note = Path(tempfile.mkdtemp()) / "n.txt"

        def broken(node=None):
            raise RuntimeError("ssh gone")
        with mock.patch.object(keepalive, "NOTE", note):
            result = keepalive.loop("big", 900, pause=60, call=lambda *a, **k: {"ok": True}, sleep=lambda n: None,
                                    session=lambda node=None: sessions.pop(0), clock=lambda: 0, repair=broken)
            self.assertEqual(result, "session ended")
            self.assertIn("ssh gone", note.read_text())

    def test_a_dead_tunnel_is_reopened_and_a_taken_port_is_reported(self):
        session = {"node": "big", "target": "u@h", "ttl_s": 1, "claimed_at": 0, "servers": [], "jobs": [],
                   "tunnels": [{"port": 8190, "pid": 1, "started_at": 1}, {"port": 8081, "pid": 2, "started_at": 1}]}
        remote._save(session)
        opened = []

        def open_one(where, port):
            if port == 8081:
                raise Problem("port 8081 is already in use")
            opened.append(port)
            return {"port": port, "pid": 9, "started_at": 5}
        with mock.patch.object(remote, "close", lambda r: None):
            fixed = remote.repair_tunnels(open_one=open_one, alive=lambda r: False)
        self.assertEqual((fixed, opened), ([8190], [8190]))
        saved = remote.load()
        self.assertEqual(saved["tunnels"][0]["pid"], 9)
        self.assertIn("8081", saved["tunnel_errors"])
        self.assertEqual(remote.repair_tunnels(open_one=open_one, alive=lambda r: True), [])

    def test_says_so_when_it_can_no_longer_renew(self):
        note = Path(tempfile.mkdtemp()) / "note.txt"
        with mock.patch.object(keepalive, "NOTE", note):
            result = keepalive.loop("big", 900, pause=1, call=lambda *a, **k: {"ok": False}, sleep=lambda n: None,
                                    session=lambda node=None: {"node": "big"}, tick=1, clock=iter(range(0, 100)).__next__, repair=lambda node=None: [])
            self.assertEqual(result, "could not renew")
            self.assertIn("could not be renewed", note.read_text())


class SeveralComputers(unittest.TestCase):
    """One session per computer: the picture maker on one, the picture reader on another."""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.object(remote, "SESSION", Path(folder.name) / "remote.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.a = {"node": "amd", "jobs": ["image"], "ttl_s": 7200, "claimed_at": 0, "target": "u@amd", "tunnels": [], "keepalive": None,
                  "servers": [{"kind": "image", "job": "image", "url": "http://127.0.0.1:8190"}]}
        self.b = {"node": "quadro", "jobs": ["vision"], "ttl_s": 7200, "claimed_at": 0, "target": "u@quadro", "tunnels": [], "keepalive": None,
                  "servers": [{"kind": "vision", "job": "vision", "url": "http://127.0.0.1:8081"}]}

    def test_sessions_are_kept_by_computer(self):
        remote._save(self.a)
        remote._save(self.b)
        self.assertEqual(set(remote.sessions()), {"amd", "quadro"})
        self.assertEqual(remote.load("quadro")["jobs"], ["vision"])
        self.assertIsNone(remote.load("nobody"))

    def test_the_old_one_session_file_is_still_read(self):
        remote.SESSION.write_text(json.dumps(self.a), encoding="utf-8")
        self.assertEqual(list(remote.sessions()), ["amd"])

    def test_stopping_one_computer_leaves_the_other(self):
        remote._save(self.a)
        remote._save(self.b)
        calls = []
        with mock.patch.object(remote, "run_there", lambda where, args, timeout=None: calls.append((where, args))), \
             mock.patch.object(cluster, "call", lambda *a, **k: {"ok": True}), \
             mock.patch("workbench.fleet.collect") as collect:    # its alerts are read before it is let go
            done = remote.stop(node="amd")
        collect.assert_called_once_with("amd", "u@amd", watching=False)
        self.assertEqual(done["node"], "amd")
        self.assertEqual(list(remote.sessions()), ["quadro"])
        self.assertEqual(calls, [("u@amd", ["stop"])])

    def test_stopping_all_stops_every_computer(self):
        remote._save(self.a)
        remote._save(self.b)
        with mock.patch.object(remote, "run_there", lambda *a, **k: {}), mock.patch.object(cluster, "call", lambda *a, **k: {"ok": True}):
            done = remote.stop()
        self.assertEqual(done["node"], "amd, quadro")
        self.assertEqual(remote.sessions(), {})
        self.assertFalse(remote.SESSION.exists())

    def test_status_joins_the_computers(self):
        remote._save({**self.a, "claimed_at": int(__import__("time").time())})
        remote._save({**self.b, "claimed_at": int(__import__("time").time())})
        st = remote.status()
        self.assertEqual(st["node"], "amd, quadro")
        self.assertEqual({x["job"] for x in st["servers"]}, {"image", "vision"})
        self.assertEqual(len(st["sessions"]), 2)

    def test_a_kind_is_stopped_where_it_runs(self):
        remote._save(self.a)
        remote._save(self.b)
        calls = []
        with mock.patch.object(remote, "run_there", lambda where, args, timeout=None: calls.append((where, args))):
            remote.stop_kind("vision")
        self.assertEqual(calls, [("u@quadro", ["stop", "vision"])])
        self.assertEqual(remote.load("quadro")["servers"], [])
        self.assertEqual(len(remote.load("amd")["servers"]), 1)

    def test_a_kind_is_stopped_only_on_the_computer_named(self):
        remote._save({**self.a, "servers": [{"kind": "image", "job": "image", "url": "http://127.0.0.1:8190"}]})
        remote._save({**self.b, "servers": [{"kind": "image", "job": "image", "url": "http://127.0.0.1:8191"}]})
        calls = []
        with mock.patch.object(remote, "run_there", lambda where, args, timeout=None: calls.append((where, args))):
            remote.stop_kind("image", node="quadro")
        self.assertEqual(calls, [("u@quadro", ["stop", "image"])])
        self.assertEqual(len(remote.load("amd")["servers"]), 1)         # the other computer's picture maker still runs
        self.assertEqual(remote.load("quadro")["servers"], [])

    def test_renewing_and_repairing_name_their_computer(self):
        remote._save({**self.a, "tunnels": [{"port": 8190, "pid": 1, "started_at": 1}]})
        remote._save(self.b)
        remote.mark_renewed(900, "quadro")
        self.assertEqual(remote.load("quadro")["ttl_s"], 900)
        self.assertEqual(remote.load("amd")["ttl_s"], 7200)
        with mock.patch.object(remote, "close", lambda r: None):
            fixed = remote.repair_tunnels(open_one=lambda w, port: {"port": port, "pid": 9, "started_at": 5}, alive=lambda r: False, node="amd")
        self.assertEqual(fixed, [8190])
        self.assertEqual(remote.load("amd")["tunnels"][0]["pid"], 9)


class SpreadImages(unittest.TestCase):
    """The same job on several computers at once: each is reached on its own port here, the first on the usual one."""
    IMAGE = {"servers": [{"job": "image", "url": "http://127.0.0.1:8190", "model": "sdxl", "card_names": ["Quadro P4000"], "cards": [0]}],
             "concurrent": True, "waiting": []}

    def machine(self, name):
        return {"node": name, "local": False, "online": True, "ram_mb": 64000, "prio": 0, "cards": [{"name": "Quadro P4000", "mb": 8192}]}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.busy, self.opened, self.there, self.broken = set(), [], [], set()
        self.machines = [self.machine("alpha"), self.machine("beta")]

        def run_there(where, args, timeout=None):
            self.there.append((where, args[0]))
            if args[0] == "ensure":
                if where.split("@")[1] in self.broken:
                    raise Problem("no card")
                return self.IMAGE
            if args[0] == "status":
                return {"ok": True, "running": [{"kind": "image", "url": "http://127.0.0.1:8190", "model": "sdxl"}]}
            return {"ok": True}

        def open_tunnel(where, port, wait=15, local=None):
            local = local or port
            if local in self.busy:
                raise Problem(f"port {local} is already in use on this computer")
            self.busy.add(local)
            self.opened.append((where.split("@")[1], port, local))
            return {"port": local, "pid": 1000 + local, "started_at": 1, **({"remote_port": port} if local != port else {})}

        for p in [mock.patch.object(remote, "SESSION", Path(folder.name) / "remote.json"), mock.patch.object(remote, "LOG", Path(folder.name)),
                  mock.patch.object(cluster, "call", lambda *a, **k: {"ok": True}), mock.patch.object(remote.cluster, "call", lambda *a, **k: {"ok": True}),
                  mock.patch.object(cluster, "machines", lambda skip=(): (self.machines, "")),
                  mock.patch.object(plan, "models_from", lambda cat, have, ram: MODELS), mock.patch.object(bench, "load", lambda: {}),
                  mock.patch.object(remote, "target", lambda n: f"u@{n}"), mock.patch.object(remote, "deploy", lambda where: True),
                   mock.patch.object(remote, "allow_card", lambda where: None),
                  mock.patch.object(remote, "run_there", run_there), mock.patch.object(remote, "open_tunnel", open_tunnel),
                  mock.patch.object(remote, "port_free", lambda port: port not in self.busy), mock.patch.object(remote, "close", lambda r: None),
                  mock.patch.object(remote.system, "start_detached", lambda *a, **k: 999), mock.patch.object(remote.system, "process_started_at", lambda pid: 1)]:
            p.start()
            self.addCleanup(p.stop)

    def urls(self, done):
        return [x["url"] for x in done["servers"]]

    def test_every_computer_gets_its_own_port_and_the_first_the_usual_one(self):
        done = remote.spread({}, "image", measure=False)
        self.assertEqual(self.urls(done), ["http://127.0.0.1:8190", "http://127.0.0.1:8191"])
        first, second = done["nodes"]                       # the planner's order (ties go by name)
        self.assertEqual(sorted(done["nodes"]), ["alpha", "beta"])
        self.assertEqual(self.opened, [(first, 8190, 8190), (second, 8190, 8191)])      # the second's own server stays on 8190 over there
        self.assertEqual(done["servers"][1]["remote_url"], "http://127.0.0.1:8190")
        self.assertNotIn("remote_url", done["servers"][0])

    def test_the_session_remembers_which_port_is_which(self):
        second = remote.spread({}, "image", measure=False)["nodes"][1]
        self.assertEqual(remote.load(second)["tunnels"][0]["remote_port"], 8190)
        self.assertEqual(remote.load(second)["servers"][0]["url"], "http://127.0.0.1:8191")
        info = remote.status()
        self.assertEqual(info["tunnels_alive"], {"8190": True, "8191": True})

    def test_asking_again_opens_no_new_tunnel_and_gives_the_same_addresses(self):
        first = self.urls(remote.spread({}, "image", measure=False))
        again = self.urls(remote.spread({}, "image", measure=False))
        self.assertEqual(first, again)
        self.assertEqual(len(self.opened), 2)

    def test_a_busy_usual_port_here_moves_them_up(self):
        self.busy.add(8190)         # a server on this computer has it
        self.assertEqual(self.urls(remote.spread({}, "image", measure=False)), ["http://127.0.0.1:8191", "http://127.0.0.1:8192"])

    def test_the_ports_of_other_kinds_are_not_taken(self):
        cat = {"kinds": {"vision": {"port": 8191}}, "apps": {"x": {"port": 8192}}}
        self.assertEqual(self.urls(remote.spread(cat, "image", measure=False)), ["http://127.0.0.1:8190", "http://127.0.0.1:8193"])

    def test_one_computer_failing_leaves_out_only_that_one(self):
        self.broken.add("alpha")
        done = remote.spread({}, "image", measure=False)
        self.assertEqual(done["nodes"], ["beta"])
        self.assertEqual(self.urls(done), ["http://127.0.0.1:8190"])      # beta is the first now: the usual port
        self.assertIsNone(remote.load("alpha"))
        self.assertIsNotNone(remote.load("beta"))

    def test_all_failing_is_an_error_and_nothing_is_left(self):
        self.broken.update({"alpha", "beta"})
        with self.assertRaises(Problem):
            remote.spread({}, "image", measure=False)
        self.assertEqual(remote.sessions(), {})

    def test_the_limit_keeps_only_that_many_computers(self):
        self.assertEqual(len(remote.spread({}, "image", limit=1, measure=False)["nodes"]), 1)

    def test_a_computer_somebody_else_holds_is_not_used(self):
        self.machines[0]["claimed_by"] = "someone@else"
        self.assertEqual(remote.spread({}, "image", measure=False)["nodes"], ["beta"])

    def test_no_computer_at_all_says_so(self):
        self.machines[:] = []
        with self.assertRaises(Problem) as why:
            remote.spread({}, "image", measure=False)
        self.assertIn("no other computer", str(why.exception))

    def test_without_spread_a_busy_port_is_still_refused(self):
        self.busy.add(8190)
        with self.assertRaises(Problem):
            remote.start({}, ["image"], node="alpha")
        self.assertIsNone(remote.load("alpha"))

    def test_a_tunnel_on_another_port_is_reopened_on_the_same_pair_of_ports(self):
        remote._save({"node": "beta", "jobs": ["image"], "ttl_s": 7200, "claimed_at": 0, "target": "u@beta", "keepalive": None, "servers": [],
                      "tunnels": [{"port": 8191, "remote_port": 8190, "pid": 1, "started_at": 1}, {"port": 8081, "pid": 2, "started_at": 1}]})
        seen = []

        def open_one(where, port, **kw):
            seen.append((port, kw))
            return {"port": kw.get("local", port), "pid": 9, "started_at": 5}
        remote.repair_tunnels(open_one=open_one, alive=lambda r: False, node="beta")
        self.assertEqual(seen, [(8190, {"local": 8191}), (8081, {})])


class Notebook(unittest.TestCase):
    ENTRIES = [  # newest first, as Muster lists them
        {"task": "image-512x512-8steps", "node": "w", "card": "Quadro M2000", "value": 0.3, "unit": "steps/s", "at": 200, "cond": "sd15, vulkan", "note": "new"},
        {"task": "image-512x512-8steps", "node": "w", "card": "Quadro M2000", "value": 0.2, "unit": "steps/s", "at": 100, "cond": "sd15", "note": "old"},
        {"task": "vision-64tokens", "node": "w", "card": "Quadro P4000", "value": 31.0, "unit": "tokens/s", "at": 150, "cond": "vl7", "note": ""},
        {"task": "something-else", "node": "w", "card": "x", "value": 1, "at": 1},
    ]

    def setUp(self):
        bench._NOTEBOOK.clear()
        self.addCleanup(bench._NOTEBOOK.clear)

    def test_the_newest_entry_of_each_machine_card_and_job_counts(self):
        with mock.patch.object(cluster, "call", return_value={"ok": True, "notes": self.ENTRIES}):
            found = bench.notebook(refresh=True)
        self.assertEqual(found["w/Quadro M2000"]["image"]["score"], 0.3)
        self.assertEqual(found["w/Quadro P4000"]["vision"]["score"], 31.0)
        self.assertNotIn("w/x", found)

    def test_without_muster_the_notebook_is_empty_and_nothing_fails(self):
        with mock.patch.object(cluster, "call", side_effect=Problem("no muster")):
            self.assertEqual(bench.notebook(refresh=True), {})

    def test_this_machines_number_beats_the_same_card_name_elsewhere(self):
        results = {"Quadro M2000": {"image": {"score": 5.0}}, "w/Quadro M2000": {"image": {"score": 0.3}}}
        self.assertEqual(bench.speeds("Quadro M2000", results, "w"), {"image": 0.3})
        self.assertEqual(bench.speeds("Quadro M2000", results, "other"), {"image": 5.0})
        self.assertEqual(bench.speeds("Quadro M2000", results), {"image": 5.0})

    def test_a_sentence_says_what_steered_the_choice(self):
        results = {"w/Quadro P4000": {"vision": {"score": 31.7, "unit": "tokens/s", "at": 1797900000}}}
        text = bench.tell("w", "Quadro P4000", "vision", results)
        self.assertIn("31.7 tokens/s", text)
        self.assertIn("w", text)
        self.assertEqual(bench.tell("w", "Quadro P4000", "image", results), "")

    def test_a_result_is_written_to_the_notebook_in_text_that_survives_the_shim(self):
        calls = []
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(bench, "FILE", Path(folder) / "b.json"), \
             mock.patch.object(cluster, "call", lambda *a, **k: calls.append(a) or {"ok": True}):
            bench.record("Quadro P4000", "vision", "vl7", 31.7, node="w", backend="vulkan")
        args = calls[0]
        self.assertEqual(args[:2], ("notes", "add"))
        self.assertTrue(all(a.startswith("b64:") for a in args if a.startswith("b64:")) and "b64:" in " ".join(args))
        self.assertIn("31.700", args)

    def test_a_notebook_that_cannot_be_written_does_not_fail_the_job(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(bench, "FILE", Path(folder) / "b.json"), \
             mock.patch.object(cluster, "call", side_effect=Problem("gateway down")):
            bench.record("Quadro P4000", "vision", "vl7", 31.7, node="w")


class FirstUse(unittest.TestCase):
    MACHINE = {"node": "w", "cards": [{"name": "Quadro M2000", "mb": 4096}, {"name": "Quadro P4000", "mb": 8192}]}

    def servers(self):
        return [{"kind": "image", "model": "sd15", "url": "http://127.0.0.1:8190", "card_names": ["Quadro M2000"], "cards": [0], "node": "w"},
                {"kind": "vision", "model": "vl7", "url": "http://127.0.0.1:8081", "card_names": ["Quadro P4000"], "cards": [1], "node": "w"}]

    def test_only_cards_never_measured_are_measured(self):
        done = []
        with mock.patch.object(cluster, "machines", return_value=([self.MACHINE], "")), \
             mock.patch.object(bench, "measure", lambda job, url: 2.0), \
             mock.patch.object(bench, "record", lambda card, job, model, score, **k: done.append((k["node"], card, job))):
            remote.measure_new(self.servers(), results={"w/Quadro P4000": {"vision": {"score": 30}}})
        self.assertEqual(done, [("w", "Quadro M2000", "image")])

    def test_a_failed_measurement_is_said_and_never_raised(self):
        with mock.patch.object(cluster, "machines", return_value=([self.MACHINE], "")), \
             mock.patch.object(bench, "measure", side_effect=Problem("the card hung")):
            remote.measure_new(self.servers(), results={})

    def test_the_name_muster_uses_for_the_card_is_what_gets_recorded(self):
        done = []
        machine = {"node": "wc", "cards": [{"name": "Advanced Micro Devices, Inc. [AMD/ATI] Ellesmere [Radeon RX 580]", "mb": 8192}]}
        server = {"kind": "image", "model": "z", "url": "http://127.0.0.1:8190", "card_names": ["AMD"], "cards": [0], "node": "wc"}
        with mock.patch.object(cluster, "machines", return_value=([machine], "")), mock.patch.object(bench, "measure", lambda j, u: 1.0), \
             mock.patch.object(bench, "record", lambda card, job, model, score, **k: done.append(card)):
            remote.measure_new([server], results={})
        self.assertEqual(done, ["Advanced Micro Devices, Inc. [AMD/ATI] Ellesmere [Radeon RX 580]"])


class RunningParts(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.object(remote, "SESSION", Path(folder.name) / "remote.json")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_each_computer_gets_its_own_jobs_and_your_files_go_to_the_picture_maker(self):
        calls = []

        def start(cat, names, node=None, **k):
            calls.append(("start", node, names, k.get("model_file")))
            return {"servers": [{"kind": names[0], "job": names[0], "url": f"http://127.0.0.1:{8190 if names[0] != 'vision' else 8081}"}]}

        def update(cat, names, node=None, **k):
            calls.append(("update", node, names, k.get("model_file")))
            return {"servers": [{"kind": names[0], "job": names[0], "url": "http://127.0.0.1:8081"}]}
        remote._save({"node": "quadro", "jobs": ["vision"], "ttl_s": 1, "claimed_at": 0, "servers": [], "tunnels": []})
        with mock.patch.object(remote, "start", start), mock.patch.object(remote, "update", update):
            done = remote.run_parts({}, [{"node": "amd", "jobs": ["image"]}, {"node": "quadro", "jobs": ["vision"]}], {"image": "dream"},
                                    model_file="/m.safetensors", measure=False)
        self.assertEqual(calls, [("start", "amd", ["dream"], "/m.safetensors"), ("update", "quadro", ["vision"], None)])
        self.assertEqual(done["where"], "amd, quadro")
        self.assertEqual({s["node"] for s in done["servers"]}, {"amd", "quadro"})


if __name__ == "__main__":
    unittest.main()


class NoStdin(unittest.TestCase):
    """A program without a console (the calling program) gives children a stdin that never ends; ssh must not wait on it."""

    def test_ssh_closes_stdin(self):
        import subprocess
        from unittest import mock
        with mock.patch("subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout=b"", stderr=b"")
            remote.ssh("u@h", "true")
            self.assertIs(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
            remote.ssh("u@h", "cat > x", stdin=b"data")
            self.assertEqual(run.call_args.kwargs["input"], b"data")
            self.assertIsNone(run.call_args.kwargs["stdin"])
