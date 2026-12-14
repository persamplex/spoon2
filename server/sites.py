"""Device bookmarks and a single, explicit browser preview action."""
import asyncio
from contextlib import closing
import json
import secrets
from urllib.parse import urlsplit

from websockets.exceptions import ConnectionClosed


def site_url(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 2048 or any(
        c.isspace() or not c.isprintable() or c == chr(92) for c in value
    ):
        raise ValueError("invalid_url")
    try:
        parts = urlsplit(value)
        if (parts.scheme in ("https", "http") and parts.hostname and
                parts.username is None and parts.port != 0):
            return value
    except ValueError:
        pass
    raise ValueError("invalid_url")


async def open_site(browsers, identifier, url):
    browser = next((b for b in browsers if b.device.id == identifier), None)
    if not browser:
        raise ValueError("offline")
    if browser.operator_lock.locked():
        raise ValueError("browser_busy")
    request_id = secrets.randbelow(2**30) + 1
    async with browser.operator_lock:
        try:
            async with asyncio.timeout(5):
                await browser.socket.send(json.dumps({
                    "id": request_id, "method": "Target.createTarget", "params": {"url": url}
                }))
                while True:
                    message = json.loads(await browser.socket.recv())
                    if isinstance(message, dict) and message.get("id") == request_id:
                        if (message.get("result") or {}).get("targetId"):
                            return
                        break
        except (ConnectionClosed, TimeoutError, ValueError, AttributeError):
            pass
    raise ValueError("preview_failed")


def site_action(db, identifier, data):
    url = site_url(data.get("url"))
    kind = data.get("kind")
    if kind not in ("input-box", "answer-box", "send-button"):
        raise ValueError("invalid_action")
    if not db.execute("SELECT 1 FROM sites WHERE device_id = ? AND url = ?", (identifier, url)).fetchone():
        raise ValueError("unknown_site")
    fields = (identifier, url, kind)
    if data["action"] == "site-action-save":
        source = data.get("source")
        if not isinstance(source, str) or len(source) > 16000:
            raise ValueError("invalid_source")
        try:
            source.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("invalid_source") from None
        db.execute("""INSERT INTO site_actions VALUES (?, ?, ?, ?)
                      ON CONFLICT(device_id, url, kind) DO UPDATE SET source = excluded.source""",
                   (*fields, source))
        return {"saved": True}
    row = db.execute("SELECT source FROM site_actions WHERE device_id = ? AND url = ? AND kind = ?", fields).fetchone()
    return {"source": row["source"] if row else ""}


async def manage_sites(registry, browsers, data):
    identifier = data.get("id")
    if not registry.secret(identifier):
        raise ValueError("unknown_device")
    action = data["action"]
    if action == "site-test":
        await open_site(browsers, identifier, site_url(data.get("url")))
        return {"opened": True}
    with closing(registry.connect()) as db, db:
        if action in ("site-action-get", "site-action-save"):
            return site_action(db, identifier, data)
        if action == "site-save":
            url = site_url(data.get("url"))
            db.execute("INSERT OR IGNORE INTO sites VALUES (?, ?)", (identifier, url))
        rows = db.execute("SELECT url FROM sites WHERE device_id = ? ORDER BY rowid", (identifier,))
        return {"sites": [row[0] for row in rows]}
