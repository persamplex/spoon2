"""Global and site-scoped credentials, preferences and verified model routing."""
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

ADMIN = ("api-list", "api-create", "api-revoke", "api-settings")
ALIASES = {"instant":"low", "fast":"low", "thinking":"high", "hard":"high"}


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS api_keys(
        id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, created TEXT NOT NULL,
        device_id TEXT NOT NULL, url TEXT NOT NULL,
        FOREIGN KEY(device_id,url) REFERENCES sites(device_id,url) ON DELETE CASCADE)""")

    db.execute("""CREATE TABLE IF NOT EXISTS global_keys(
        id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, created TEXT NOT NULL)""")
    db.execute("CREATE TABLE IF NOT EXISTS api_options(name TEXT PRIMARY KEY, enabled INTEGER)")


DEFAULTS = dict(global_keys=True, playground=True, memory=True, structured=True, live=True, repair=True)


def options(db):
    return DEFAULTS | {name: bool(value) for name, value in db.execute("SELECT * FROM api_options") if name in DEFAULTS}


def routes(db, scope):
    sites = db.execute("SELECT device_id,url FROM verified_site_actions") if scope is None else [scope]
    for site in sites:
        models, levels = catalog(db, tuple(site))
        for model in models:
            yield model, (tuple(site), models, levels)


def resolve(db, available, model, effort):
    if model not in available:
        raise ValueError("model_not_found")
    return plan(db, *available[model], model, effort)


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
        if options(db)["global_keys"]:
            row = db.execute("SELECT id FROM global_keys WHERE digest=?", (digest(key),)).fetchone()
            if row:
                return row[0], None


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
        if action == "api-settings":
            name, enabled = data.get("name"), data.get("enabled")
            if not isinstance(name,str) or name not in DEFAULTS or type(enabled) is not bool:
                raise ValueError("invalid_setting")
            db.execute("INSERT OR REPLACE INTO api_options VALUES (?,?)", (name,enabled))
            if name in ("structured","memory"):
                db.execute("INSERT OR REPLACE INTO api_options VALUES ('epoch',?)", (secrets.randbits(60),))
        result = {"settings":options(db)}
        if action == "api-create":
            site = data.get("id"), data.get("url")
            universal = site == (None,None) and result["settings"]["global_keys"]
            if not universal and (not all(isinstance(s, str) for s in site) or not verified(db, site)):
                raise ValueError("unverified_site")
            if db.execute("SELECT (SELECT count(*) FROM api_keys)+(SELECT count(*) FROM global_keys)").fetchone()[0] >= 100:
                raise ValueError("key_limit")
            key = "sk-sp2-" + secrets.token_urlsafe(32)
            record = (secrets.token_hex(10), digest(key), timestamp())
            if universal:
                db.execute("INSERT INTO global_keys VALUES (?,?,?)", record)
            else:
                db.execute("INSERT INTO api_keys VALUES (?,?,?,?,?)", (*record,*site))
            result["key"] = key
        elif action == "api-revoke":
            key_id = data.get("key_id")
            if not isinstance(key_id, str) or not any(
                    db.execute(f"DELETE FROM {table} WHERE id=?", (key_id,)).rowcount
                    for table in ("api_keys","global_keys")):
                raise ValueError("unknown_key")
        result["keys"] = [dict(r) for r in db.execute(
            "SELECT id,created,device_id,url FROM api_keys UNION ALL SELECT id,created,NULL,NULL FROM global_keys ORDER BY created DESC")]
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
