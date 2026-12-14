"""Check the panel key format and Windows-protected connection profile."""

import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bridge" / "windows"))
from connection_settings import Connection, load_connection, parse_connection_key, save_connection


class WindowsConnectionTest(unittest.TestCase):
    def setUp(self):
        self.device = "a" * 32
        self.secret = "b" * 64
        self.connection = Connection("wss://panel.example.test:8443/spoon2/native/ws", self.device, self.secret)

    def test_connection_key_contains_every_setting(self):
        key = f"SP2:panel.example.test:8443:{self.device}:{self.secret}"
        self.assertEqual(parse_connection_key(key), self.connection)
        self.assertNotIn(self.secret, repr(self.connection))

    def test_invalid_key_cannot_supply_a_url_or_credentials(self):
        for host in ("https://panel.example.test", "login@panel.example.test", "panel.example.test/?code=1"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                parse_connection_key(f"SP2:{host}:{self.device}:{self.secret}")

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI required")
    def test_saved_settings_survive_reopening_without_plaintext(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "connection.dpapi"
            self.assertIsNone(load_connection(path))
            save_connection(self.connection, path)
            self.assertNotIn(self.secret, path.read_text(encoding="ascii"))
            self.assertEqual(load_connection(path), self.connection)
            updated = Connection(self.connection.server, self.device, "c" * 64)
            save_connection(updated, path)
            self.assertEqual(load_connection(path), updated)
