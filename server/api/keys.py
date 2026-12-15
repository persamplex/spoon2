"""Revocable global and site keys. Plaintext is returned once at creation."""
import hashlib
import secrets
from contextlib import closing

from trace_log import timestamp


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS api_keys(
        id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, created TEXT NOT NULL,
        device_id TEXT NOT NULL, url TEXT NOT NULL,
        FOREIGN KEY(device_id,url) REFERENCES sites(device_id,url) ON DELETE CASCADE)""")

    db.execute("""CREATE TABLE IF NOT EXISTS global_keys(
        id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, created TEXT NOT NULL)""")
    for table in ("api_keys", "global_keys"):
        if "name" not in {row[1] for row in db.execute(f"PRAGMA table_info({table})")}:
            db.execute(f"ALTER TABLE {table} ADD COLUMN name TEXT NOT NULL DEFAULT ''")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def authenticate(registry, authorization):
    scheme, _, key = authorization.partition(" ")
    if scheme.lower() != "bearer" or not key.startswith("sk-sp2-") or len(key) > 100:
        return None
    with closing(registry.connect()) as db:
        row = db.execute("SELECT id,device_id,url FROM api_keys WHERE digest=?", (digest(key),)).fetchone()
        if row:
            return row[0], tuple(row)[1:]
        enabled = db.execute("SELECT enabled FROM api_options WHERE name='global_keys'").fetchone()
        if not enabled or enabled[0]:
            row = db.execute("SELECT id FROM global_keys WHERE digest=?", (digest(key),)).fetchone()
            if row:
                return row[0], None


def create(db, name, site):
    if not isinstance(name,str) or len(name.strip()) > 64 or not name.replace("\u200c","").isprintable():
        raise ValueError("invalid_key_name")
    if db.execute("SELECT (SELECT count(*) FROM api_keys)+(SELECT count(*) FROM global_keys)").fetchone()[0] >= 100:
        raise ValueError("key_limit")
    key = "sk-sp2-" + secrets.token_urlsafe(32)
    record = (secrets.token_hex(10), digest(key), timestamp(), name.strip())
    if site:
        db.execute("INSERT INTO api_keys(id,digest,created,name,device_id,url) VALUES (?,?,?,?,?,?)", (*record,*site))
    else:
        db.execute("INSERT INTO global_keys(id,digest,created,name) VALUES (?,?,?,?)", record)
    return key


def revoke(db, key_id):
    if not isinstance(key_id, str) or not any(
            db.execute(f"DELETE FROM {table} WHERE id=?", (key_id,)).rowcount
            for table in ("api_keys","global_keys")):
        raise ValueError("unknown_key")


def list_keys(db):
    return [dict(row) for row in db.execute("""
        SELECT id,created,name,device_id,url FROM api_keys UNION ALL
        SELECT id,created,name,NULL,NULL FROM global_keys ORDER BY created DESC""")]
