"""The Linux firewall logic, with ufw and the network pretended."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workbench import system_linux as linux


class Ufw(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = Path(folder.name) / "ufw.conf"
        settings.write_text("ENABLED=yes\n")
        self.ran = []
        for name, value in (("UFW_SETTINGS", settings), ("RULES_ADDED", Path(folder.name) / "rules.json"),
                            ("_has_ufw", lambda: True), ("_local_network", lambda: "192.168.1.0/24"),
                            ("_ufw", lambda *words: self.ran.append(" ".join(words)) or True)):
            patch = mock.patch.object(linux, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_add_then_remove(self):
        self.assertFalse(linux.lan_allowed(8190))
        self.assertTrue(linux.allow_lan(8190))
        self.assertTrue(linux.lan_allowed(8190))
        self.assertTrue(linux.remove_lan_rules())
        self.assertFalse(linux.lan_allowed(8190))
        self.assertEqual(self.ran, [
            "allow from 192.168.1.0/24 to any port 8190 proto tcp comment GenerativeWorkbench",
            "delete allow from 192.168.1.0/24 to any port 8190 proto tcp"])

    def test_switched_off(self):
        linux.UFW_SETTINGS.write_text("ENABLED=no\n")
        self.assertTrue(linux.lan_allowed(8190))

    def test_without_ufw_the_user_is_told_the_port(self):
        with mock.patch.object(linux, "_has_ufw", lambda: False):
            self.assertIn("TCP port 8190", linux.manual_firewall(8190))
            self.assertIsNone(linux.lan_allowed(8190))
            self.assertFalse(linux.allow_lan(8190))
        self.assertEqual(self.ran, [])


if __name__ == "__main__":
    unittest.main()
