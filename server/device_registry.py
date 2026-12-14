"""Persistent enrollment and per-device authentication keys."""

import hmac
from contextlib import closing
from pathlib import Path
import sqlite3

from trace_log import trace_id


class DeviceRegistry:
    def __init__(self, path, master_key):
        self.path = Path(path)
        self.master_key = master_key.encode()
        with closing(self.connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS devices (id TEXT PRIMARY KEY, name TEXT NOT NULL, last_seen TEXT)")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=1)
        db.row_factory = sqlite3.Row
        return db

    def add(self, name):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64 or not name.strip().isprintable():
            raise ValueError("invalid_name")
        identifier = trace_id()
        with closing(self.connect()) as db, db:
            if db.execute("SELECT COUNT(*) FROM devices").fetchone()[0] >= 128:
                raise ValueError("device_limit")
            db.execute("INSERT INTO devices (id, name) VALUES (?, ?)", (identifier, name.strip()))
        return identifier

    def secret(self, identifier):
        if not isinstance(identifier, str) or len(identifier) != 32:
            return None
        with closing(self.connect()) as db:
            row = db.execute("SELECT id FROM devices WHERE id = ?", (identifier,)).fetchone()
        if row:
            return hmac.digest(self.master_key, ("spoon2.device.v1:" + identifier).encode(), "sha256").hex()
        return None

    def seen(self, identifier, timestamp):
        with closing(self.connect()) as db, db:
            db.execute("UPDATE devices SET last_seen = ? WHERE id = ?", (timestamp, identifier))

    def snapshots(self, devices):
        online = {device.id: device.snapshot() for device in devices}
        with closing(self.connect()) as db:
            rows = db.execute("SELECT * FROM devices ORDER BY name COLLATE NOCASE, id").fetchall()
        enrolled = []
        for row in rows:
            live = online.pop(row["id"], None)
            enrolled.append({
                "kind": "windows_bridge", "online": False, **dict(row), **(live or {}),
                "registered": True,
            })
        return enrolled + list(online.values())
