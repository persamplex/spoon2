"""Bounded activity history. Store event metadata only, never request bodies."""
import re
import sqlite3
from contextlib import closing

from trace_log import timestamp, trace

LIMIT = 50
KINDS = ("models", "thinking", "input-box", "send-button", "answer-box")
READS = ("site-logs", "choice-list", "rule-list", "site-flow-get", "site-action-get", "site-list")


def install_logs(db):
    db.execute("""CREATE TABLE IF NOT EXISTS site_logs (
        id INTEGER PRIMARY KEY, device_id TEXT NOT NULL, url TEXT NOT NULL,
        time TEXT NOT NULL, event TEXT NOT NULL, kind TEXT NOT NULL,
        outcome TEXT NOT NULL, trace_id TEXT NOT NULL,
        FOREIGN KEY(device_id,url) REFERENCES sites(device_id,url) ON DELETE CASCADE)""")
    db.execute("CREATE INDEX IF NOT EXISTS site_recent ON site_logs(device_id,url,id DESC)")


def scope(data):
    site = data.get("id"), data.get("url")
    if not all(isinstance(part, str) and part for part in site):
        return None
    return site


def activity(registry, data, event, outcome, identifier):
    if not registry or event in READS or not event.startswith(("choice-", "site-", "rule-", "error-", "api-")):
        return
    site = scope(data)
    if not site:
        return
    kind = data.get("kind") if data.get("kind") in KINDS else ""
    if not isinstance(outcome, str) or not re.fullmatch("[a-z0-9_]{1,80}", outcome):
        outcome = "failed"
    try:
        with closing(registry.connect()) as db, db:
            db.execute("""INSERT INTO site_logs(device_id,url,time,event,kind,outcome,trace_id)
                SELECT device_id,url,?,?,?,?,? FROM sites WHERE device_id=? AND url=?""",
                (timestamp(), event, kind, outcome, identifier, *site))
            db.execute("""DELETE FROM site_logs WHERE device_id=? AND url=? AND id < (
                SELECT id FROM site_logs WHERE device_id=? AND url=? ORDER BY id DESC LIMIT 1 OFFSET ?)""",
                (*site, *site, LIMIT - 1))
    except sqlite3.Error:
        trace("site.history", identifier, outcome="write_failed")


def recent(registry, data):
    site = scope(data)
    with closing(registry.connect()) as db:
        if not site or not db.execute("SELECT 1 FROM sites WHERE device_id=? AND url=?", site).fetchone():
            raise ValueError("unknown_site")
        rows = db.execute("""SELECT time,event,kind,outcome,trace_id FROM site_logs
            WHERE device_id=? AND url=? ORDER BY id DESC LIMIT ?""", (*site, LIMIT))
        return {"logs": [dict(row) for row in rows]}
