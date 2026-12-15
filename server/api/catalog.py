"""Global and site-scoped credentials, preferences and verified model routing."""
import json
import re
import secrets
from contextlib import closing
from urllib.parse import urlsplit

import thinking
from api import keys
from site_rules import read_rules
from sites import configured_selector, KINDS
from system_rules import settings

ADMIN = ("api-list", "api-create", "api-revoke", "api-settings")


def install(db):
    keys.install(db)
    db.execute("CREATE TABLE IF NOT EXISTS api_options(name TEXT PRIMARY KEY, enabled INTEGER)")


DEFAULTS = dict(global_keys=True, playground=True, memory=True, structured=True, live=True, repair=True,
                idle_page=False, keep_alive=True)
LIMITS = {"idle_count": (1, 10, 1), "keep_seconds": (1, 86400, 900)}


def options(db):
    values = dict(db.execute("SELECT * FROM api_options"))
    settings = {name:bool(values.get(name, default)) for name,default in DEFAULTS.items()}
    for name,(low,high,default) in LIMITS.items():
        value = values.get(name,default)
        settings[name] = value if type(value) is int and low <= value <= high else default
    return settings


def routes(db, scope):
    sites = db.execute("SELECT device_id,url FROM verified_site_actions") if scope is None else [scope]
    for site in sites:
        models, levels, _ = catalog(db, tuple(site))
        for model in models:
            yield model, (tuple(site), models, levels)


def resolve(db, available, model, effort):
    if model not in available:
        raise ValueError("model_not_found")
    return plan(db, *available[model], model, effort)


def verified(db, site):
    return db.execute("SELECT 1 FROM verified_site_actions WHERE device_id=? AND url=?", site).fetchone()


def catalog(db, site):
    device, url = site
    base = urlsplit(url).hostname + "-" + keys.digest(device + "\0" + url)[:10]
    models = {base + "-default": ("Default", [])}
    for name, steps in db.execute(
            "SELECT name,steps FROM site_choices WHERE device_id=? AND url=? AND kind='models' ORDER BY rowid", site):
        slug = re.sub("[^a-z0-9]+", "-", name.lower()).strip("-") or "model"
        models[f"{base}-{slug}-{keys.digest(name)[:8]}"] = (name, json.loads(steps))
    return models, *thinking.paths(db,site)


def administer(registry, data):
    with closing(registry.connect()) as db, db:
        action = data["action"]
        if action == "api-settings":
            name, enabled = data.get("name"), data.get("enabled")
            if not isinstance(name,str):
                raise ValueError("invalid_setting")
            if name in LIMITS:
                low, high, _ = LIMITS[name]
                enabled = data.get("value")
                if type(enabled) is not int or not low <= enabled <= high:
                    raise ValueError("invalid_setting")
            elif name not in DEFAULTS or type(enabled) is not bool:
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
            result["key"] = keys.create(db, data.get("name",""), None if universal else site)
        elif action == "api-revoke":
            keys.revoke(db, data.get("key_id"))
        result["keys"] = keys.list_keys(db)
        result["sites"] = []
        for device, url, name in db.execute("""SELECT device_id,url,name FROM verified_site_actions
                                               JOIN devices ON devices.id=device_id"""):
            models, _, labels = catalog(db, (device, url))
            result["sites"].append(dict(id=device, url=url, name=name, levels=list(labels), thinking=labels,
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
