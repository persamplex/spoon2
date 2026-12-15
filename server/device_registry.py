"""Persistent enrollment and per-device authentication keys."""

import thinking
import hmac
from contextlib import closing
import sqlite3

from site_rules import install_rules
from site_logs import install_logs
from api.catalog import install as install_api
from trace_log import trace_id


class DeviceRegistry:
    def __init__(self, path, master_key):
        self.path = path
        self.master_key = master_key.encode()
        with closing(self.connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS devices (id TEXT PRIMARY KEY, name TEXT NOT NULL, last_seen TEXT)")

            db.execute("""CREATE TABLE IF NOT EXISTS sites (
                device_id TEXT REFERENCES devices(id) ON DELETE CASCADE,
                url TEXT NOT NULL, PRIMARY KEY (device_id, url))""")

            db.execute("""CREATE TABLE IF NOT EXISTS site_actions (
                device_id TEXT NOT NULL, url TEXT NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL,
                PRIMARY KEY (device_id, url, kind),
                FOREIGN KEY (device_id, url) REFERENCES sites(device_id, url) ON DELETE CASCADE)""")

            db.execute("""CREATE TABLE IF NOT EXISTS site_action_selectors (
                device_id TEXT NOT NULL, url TEXT NOT NULL, kind TEXT NOT NULL, selector TEXT NOT NULL,
                PRIMARY KEY (device_id, url, kind),
                FOREIGN KEY (device_id, url) REFERENCES sites(device_id, url) ON DELETE CASCADE)""")

            db.execute("""CREATE TABLE IF NOT EXISTS verified_site_actions (
                device_id TEXT NOT NULL, url TEXT NOT NULL, PRIMARY KEY (device_id, url),
                FOREIGN KEY (device_id, url) REFERENCES sites(device_id, url) ON DELETE CASCADE)""")

            db.execute("""CREATE TABLE IF NOT EXISTS managed_tabs (
                device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
                url TEXT NOT NULL, target TEXT NOT NULL,
                PRIMARY KEY (device_id, url), UNIQUE(device_id, target))""")

            db.execute("""CREATE TABLE IF NOT EXISTS site_choices (
                device_id TEXT NOT NULL, url TEXT NOT NULL, kind TEXT NOT NULL,
                name TEXT NOT NULL COLLATE NOCASE, steps TEXT NOT NULL,
                PRIMARY KEY (device_id, url, kind, name),
                FOREIGN KEY (device_id, url) REFERENCES sites(device_id, url) ON DELETE CASCADE)""")
            install_rules(db)
            install_logs(db)
            thinking.install(db)
            install_api(db)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=1)
        db.execute("PRAGMA foreign_keys = ON")
        db.row_factory = sqlite3.Row
        return db

    def managed_tabs(self, device):
        with closing(self.connect()) as db:
            return dict(db.execute("SELECT url,target FROM managed_tabs WHERE device_id=?", (device,)))

    def track_tab(self, device, target, url=None):
        with closing(self.connect()) as db, db:
            if url is None:
                db.execute("DELETE FROM managed_tabs WHERE device_id=? AND target=?", (device, target))
            else:
                db.execute("INSERT OR REPLACE INTO managed_tabs VALUES (?,?,?)", (device, url, target))

    def add(self, name):
        name = name.strip() if isinstance(name, str) else ""
        if not 1 <= len(name) <= 64 or not name.isprintable():
            raise ValueError("invalid_name")
        identifier = trace_id()
        with closing(self.connect()) as db, db:
            if db.execute("SELECT COUNT(*) FROM devices").fetchone()[0] >= 128:
                raise ValueError("device_limit")
            db.execute("INSERT INTO devices (id, name) VALUES (?, ?)", (identifier, name))
        return identifier

    def secret(self, identifier):
        if not isinstance(identifier, str) or len(identifier) != 32:
            return None
        with closing(self.connect()) as db:
            row = db.execute("SELECT id FROM devices WHERE id = ?", (identifier,)).fetchone()
        if row:
            context = ("spoon2.device.v1:" + identifier).encode()
            return hmac.digest(self.master_key, context, "sha256").hex()

    def delete(self, identifier):
        if not isinstance(identifier, str) or len(identifier) != 32:
            return False
        with closing(self.connect()) as db, db:
            return db.execute("DELETE FROM devices WHERE id = ?", (identifier,)).rowcount == 1

    def seen(self, identifier, timestamp):
        # A timestamp can wait until the next heartbeat. A busy database
        # must not tear down the bridge and discard its in-memory tab state.
        try:
            with closing(self.connect()) as db, db:
                db.execute("PRAGMA busy_timeout = 50")
                db.execute("UPDATE devices SET last_seen = ? WHERE id = ?", (timestamp, identifier))
        except sqlite3.OperationalError as exc:
            if getattr(exc,"sqlite_errorcode",0) not in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED):
                raise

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
