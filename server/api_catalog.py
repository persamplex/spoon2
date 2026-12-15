"""One revocable API credential grants access to one verified device/site."""
import hashlib
import json
import re
import secrets
from contextlib import closing
from urllib.parse import urlsplit

from site_rules import read_rules
from sites import configured_selector, KINDS
from system_rules import settings
from trace_log import timestamp

ADMIN = ("api-list", "api-create", "api-revoke")
ALIASES = {"instant":"low", "fast":"low", "thinking":"high", "hard":"high"}


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS api_keys(
        id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, created TEXT NOT NULL,
        device_id TEXT NOT NULL, url TEXT NOT NULL,
        FOREIGN KEY(device_id,url) REFERENCES sites(device_id,url) ON DELETE CASCADE)""")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def authenticate(registry, authorization):
    scheme, _, key = authorization.partition(" ")
    if scheme.lower() != "bearer" or not key.startswith("sk-sp2-") or len(key) > 100:
        return None
    with closing(registry.connect()) as db:
        row = db.execute("SELECT device_id,url FROM api_keys WHERE digest=?", (digest(key),)).fetchone()
        return tuple(row) if row else None


def verified(db, site):
    return db.execute("SELECT 1 FROM verified_site_actions WHERE device_id=? AND url=?", site).fetchone()


def catalog(db, site):
    device, url = site
    base = urlsplit(url).hostname + "-" + digest(device + "\0" + url)[:10]
    models = {base + "-default": ("Default", [])}
    levels = {}
    for kind, name, steps in db.execute(
            "SELECT kind,name,steps FROM site_choices WHERE device_id=? AND url=? ORDER BY rowid", site):
        if kind == "models":
            slug = re.sub("[^a-z0-9]+", "-", name.lower()).strip("-") or "model"
            models[f"{base}-{slug}-{digest(name)[:8]}"] = (name, json.loads(steps))
        else:
            levels[name.casefold()] = json.loads(steps)
    for name, alias in ALIASES.items():
        if name in levels:
            levels.setdefault(alias, levels[name])
    return models, levels


def administer(registry, data):
    with closing(registry.connect()) as db, db:
        action = data["action"]
        result = {}
        if action == "api-create":
            site = data.get("id"), data.get("url")
            if not all(isinstance(s, str) for s in site) or not verified(db, site):
                raise ValueError("unverified_site")
            if db.execute("SELECT count(*) FROM api_keys").fetchone()[0] >= 100:
                raise ValueError("key_limit")
            key = "sk-sp2-" + secrets.token_urlsafe(32)
            db.execute("INSERT INTO api_keys VALUES (?,?,?,?,?)",
                       (secrets.token_hex(10), digest(key), timestamp(), *site))
            result["key"] = key
        elif action == "api-revoke":
            key_id = data.get("key_id")
            if not isinstance(key_id, str) or not db.execute("DELETE FROM api_keys WHERE id=?", (key_id,)).rowcount:
                raise ValueError("unknown_key")
        result["keys"] = [dict(r) for r in db.execute(
            "SELECT id,created,device_id,url FROM api_keys ORDER BY rowid DESC")]
        result["sites"] = []
        for device, url, name in db.execute("""SELECT device_id,url,name FROM verified_site_actions
                                               JOIN devices ON devices.id=device_id"""):
            models, levels = catalog(db, (device, url))
            result["sites"].append(dict(id=device, url=url, name=name, levels=list(levels),
                                        models={key: label for key, (label, _) in models.items()}))
        return result


def plan(db, site, models, levels, model, effort):
    if not isinstance(model, str) or model not in models:
        raise ValueError("model_not_found")
    if effort is not None and (not isinstance(effort, str) or effort.casefold() not in levels):
        raise ValueError("unsupported_effort")
    return dict(site=site, selectors={k:configured_selector(db, (*site, k)) for k in KINDS},
                paths=[models[model][1], levels[effort.casefold()] if effort else []],
                rules=read_rules(db, site), system=settings(db, site))
