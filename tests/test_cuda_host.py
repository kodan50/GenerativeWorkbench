"""A CUDA build picks a g++ that the installed nvcc supports."""
import unittest

from workbench.system_linux import host_compiler_flags, pick_backend


def nvcc(version):
    return f"Cuda compilation tools, release {version}, V{version}.0\n"


def have(*tools):
    return lambda tool: tool in tools


class CudaHost(unittest.TestCase):
    def test_cuda_124_with_gxx_14_uses_13(self):
        flags = host_compiler_flags(nvcc("12.4"), 14, have("gcc-13", "g++-13", "gcc-14", "g++-14"), env={})
        self.assertEqual(flags, ["-DCMAKE_C_COMPILER=gcc-13", "-DCMAKE_CXX_COMPILER=g++-13",
                                 "-DCMAKE_CUDA_HOST_COMPILER=g++-13"])

    def test_falls_back_to_an_older_one(self):
        flags = host_compiler_flags(nvcc("12.4"), 14, have("gcc-12", "g++-12"), env={})
        self.assertIn("-DCMAKE_CXX_COMPILER=g++-12", flags)

    def test_nothing_to_change(self):
        self.assertEqual(host_compiler_flags(nvcc("12.8"), 14, have(), env={}), [])    # supported
        self.assertEqual(host_compiler_flags(nvcc("12.4"), 13, have(), env={}), [])    # default is fine
        self.assertEqual(host_compiler_flags(nvcc("13.0"), 15, have(), env={}), [])    # newer than known
        self.assertEqual(host_compiler_flags("", 14, have(), env={}), [])              # no nvcc
        self.assertEqual(host_compiler_flags(nvcc("12.4"), None, have(), env={}), [])  # no g++

    def test_respects_the_users_own_choice(self):
        for name in ("CC", "CXX", "CUDAHOSTCXX"):
            self.assertEqual(host_compiler_flags(nvcc("12.4"), 14, have("gcc-13", "g++-13"), env={name: "x"}), [])

    def test_older_cuda_versions(self):
        self.assertIn("-DCMAKE_CXX_COMPILER=g++-12", host_compiler_flags(nvcc("12.2"), 14, have("gcc-12", "g++-12"), env={}))
        self.assertIn("-DCMAKE_CXX_COMPILER=g++-11", host_compiler_flags(nvcc("11.8"), 13, have("gcc-11", "g++-11"), env={}))

    def test_nothing_installed_gives_a_warning_and_no_flags(self):
        self.assertEqual(host_compiler_flags(nvcc("12.4"), 14, have(), env={}), [])


class Backend(unittest.TestCase):
    def test_automatic_choice(self):
        self.assertEqual(pick_backend("auto", True, True), "cuda")
        self.assertEqual(pick_backend("auto", True, False), "vulkan")    # no nvcc: do not demand the toolkit
        self.assertEqual(pick_backend("auto", False, True), "vulkan")    # no NVIDIA card
        self.assertEqual(pick_backend("gpu", True, True), "cuda")        # unknown words mean automatic
        self.assertEqual(pick_backend("gpu", False, True), "vulkan")

    def test_forced_choice(self):
        self.assertEqual(pick_backend("vulkan", True, True), "vulkan")
        self.assertEqual(pick_backend("cuda", False, False), "cuda")


class Catalog(unittest.TestCase):
    def test_cuda_options_replace_the_vulkan_ones(self):
        from workbench import catalog
        music = catalog.load()["kinds"]["music"]["program"]
        self.assertIn("-DGGML_VULKAN=ON", music["cmake"])
        self.assertIn("-DGGML_CUDA=ON", music["cmake_cuda"])
        self.assertIn("-DGGML_VULKAN=OFF", music["cmake_cuda"])


class Plan(unittest.TestCase):
    """Which programs are compiled, and with what, depending on the chosen backend."""

    def plan(self, kind, backend):
        from unittest import mock
        from workbench import catalog, install
        with mock.patch.object(install.system, "build_backend", return_value=backend):
            return install.build_plan(catalog.load()["kinds"][kind]["program"])

    def test_image_and_video_are_downloaded_unless_cuda(self):
        for kind in ("image", "video"):
            self.assertEqual(self.plan(kind, "vulkan"), (None, False))
            settings, cuda = self.plan(kind, "cuda")
            self.assertTrue(cuda)
            self.assertIn("-DSD_CUDA=ON", settings["cmake"])
            self.assertEqual(settings["name"], "stable-diffusion.cpp")

    def test_music_is_always_compiled(self):
        settings, cuda = self.plan("music", "vulkan")
        self.assertFalse(cuda)
        self.assertIn("-DGGML_VULKAN=ON", settings["cmake"])
        settings, cuda = self.plan("music", "cuda")
        self.assertTrue(cuda)
        self.assertIn("-DGGML_CUDA=ON", settings["cmake"])

    def test_cuda_sources_are_pinned_and_complete(self):
        from workbench import catalog
        for kind in ("image", "video"):
            cuda = catalog.load()["kinds"][kind]["program"]["cuda"]
            into = {piece["into"] for piece in cuda["source"]}
            self.assertEqual(into, {"", "ggml", "thirdparty/libwebp", "thirdparty/libwebm", "thirdparty/cutlass",
                                    cuda["frontend"]["into"]})
            for piece in cuda["source"]:
                self.assertRegex(piece["sha256"], r"^[0-9a-f]{64}$")
                self.assertRegex(piece["url"], r"/archive/[0-9a-f]{40}\.zip$")   # a commit, not a branch
            for key in ("node_sha256", "pnpm_sha256"):
                self.assertRegex(cuda["frontend"][key], r"^[0-9a-f]{64}$")


class CardEnv(unittest.TestCase):
    def test_music_gets_the_nvidia_settings_only_on_nvidia(self):
        from workbench import catalog, servers
        music = catalog.load()["kinds"]["music"]
        nvidia = [("NVIDIA GeForce RTX 3070 Ti", 8192)]
        self.assertEqual(servers.card_env(music, nvidia, False),
                         {"GGML_VK_DISABLE_COOPMAT": "1", "GGML_VK_DISABLE_COOPMAT2": "1"})
        self.assertEqual(servers.card_env(music, nvidia, True), {})                                  # on the CPU
        self.assertEqual(servers.card_env(music, [("Intel(R) UHD Graphics 770", 2048)], False), {})
        self.assertEqual(servers.card_env({"name": "image"}, nvidia, False), {})                     # not asked for


if __name__ == "__main__":
    unittest.main()
