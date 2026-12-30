import unittest
from pathlib import Path
from unittest import mock

from workbench import catalog, download_all
from workbench.common import Problem


class DownloadAll(unittest.TestCase):
    def setUp(self):
        self.cat = catalog.load()

    def test_the_very_large_models_are_left_out_unless_asked(self):
        take, left = download_all.chosen_models(self.cat)
        self.assertIn("sd15", take)
        self.assertIn("deepseek-v4.1-flash", left)
        self.assertIn("deepseek-v4.1-flash", download_all.chosen_models(self.cat, max_gb=0)[0])
        self.assertEqual(download_all.chosen_models(self.cat, ["deepseek-v4.1-flash"]), (["deepseek-v4.1-flash"], []))
        with self.assertRaises(Problem):
            download_all.chosen_models(self.cat, ["nothing"])

    def test_nothing_is_fetched_without_yes_and_one_failure_does_not_stop_the_rest(self):
        fetched = []

        def fake(url, dest, checksum):
            fetched.append(url)
            if len(fetched) == 1:
                raise Problem("no")
        with mock.patch.object(catalog, "CACHE", Path(__file__).parent / "no-such-folder"), \
                mock.patch.object(download_all.install, "download", fake):
            data, _ = download_all.run(self.cat, ["qwen-image-21"])
            self.assertEqual((fetched, data["done"]), ([], False))
            with mock.patch.object(download_all.shutil, "disk_usage", lambda p: mock.Mock(free=10**15)):
                data, _ = download_all.run(self.cat, ["qwen-image-21"], yes=True)
        self.assertEqual(len(fetched), data["files"])
        self.assertEqual(len(data["failed"]), 1)


if __name__ == "__main__":
    unittest.main()
