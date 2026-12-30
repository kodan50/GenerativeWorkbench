"""A second build of the image program: staged beside the usual one, timed, and only then switched to."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import catalog, engines, system_linux, tune
from workbench.common import Problem


class Builds(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.cat = {"kinds": {"image": {"program": {"name": "sdcpp", "executable": "sd-server", "cuda": {}}}}}
        for p in [mock.patch.object(catalog, "BACKENDS", self.dir / "backends.json"),
                  mock.patch.object(catalog, "area", lambda cat, kind: self.dir)]:
            p.start()
            self.addCleanup(p.stop)

    def make(self, folder):
        path = self.dir / folder / ("sd-server" + catalog.system.EXE)
        path.parent.mkdir(parents=True)
        path.write_bytes(b"x")

    def test_switching_needs_the_build_and_can_be_undone(self):
        self.make("sdcpp")
        with self.assertRaises(Problem):
            tune.use(self.cat, "cuda")
        self.make("sdcpp-cuda")
        self.assertEqual(catalog.program_path(self.cat, "image").parent.name, "sdcpp")
        tune.use(self.cat, "cuda")
        self.assertEqual(catalog.program_path(self.cat, "image").parent.name, "sdcpp-cuda")
        self.assertTrue(tune.built(self.cat, "usual"))
        tune.use(self.cat, "usual")
        self.assertEqual(catalog.program_path(self.cat, "image").parent.name, "sdcpp")

    def test_cuda_cards_are_recognised(self):
        done = mock.Mock(stdout="CUDA0\tNVIDIA GeForce GTX 1070\n", stderr="")
        with mock.patch.object(engines.subprocess, "run", return_value=done):
            self.assertEqual(engines._devices(Path("sd-server")), [("CUDA0", "NVIDIA GeForce GTX 1070")])

    def test_the_compiler_is_chosen_from_what_gxx_really_prints(self):
        said = {"nvcc": "Cuda compilation tools, release 12.4, V12.4.131\n", "g++": "14\n"}
        with mock.patch.object(system_linux.shutil, "which", lambda tool: tool), mock.patch.dict(system_linux.os.environ, {}, clear=True), \
             mock.patch.object(system_linux.subprocess, "run", lambda cmd, **k: mock.Mock(stdout=said[cmd[0]])):
            self.assertIn("-DCMAKE_CXX_COMPILER=g++-13", system_linux.cuda_host_flags())


if __name__ == "__main__":
    unittest.main()
