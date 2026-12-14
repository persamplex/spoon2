"""Built-in conditions are independent of saved CSS detectors."""
from contextlib import contextmanager

from websockets.exceptions import ConnectionClosed

from site_rules import RuleHit, handle_hit

REPLY_TIMEOUT = 28
DEFAULTS = {
    "no_reply": ("No reply", "No new reply within 28 seconds of sending.", ("report", "reload", "clear_reload", "off")),
    "site_unavailable": ("Site unavailable", "Chrome failed to load this site or the browser is offline.", ("report", "reload", "off")),
    "device_offline": ("Device offline", "The device bridge is disconnected. Reconnect it to resume.", ("report", "off")),
}


def settings(db, site):
    overrides = dict(db.execute("SELECT code,reaction FROM system_rules WHERE device_id=? AND url=?", site))
    return {code: overrides.get(code, "report") for code in DEFAULTS}


def configure(db, site, data):
    if data["action"] == "rule-system-save":
        code, reaction = data.get("code"), data.get("reaction")
        if not isinstance(code, str) or code not in DEFAULTS or reaction not in DEFAULTS[code][2]:
            raise ValueError("invalid_reaction")
        db.execute("INSERT OR REPLACE INTO system_rules VALUES (?,?,?,?)", (*site, code, reaction))
    values = settings(db, site)
    return [{"code": code, "label": label, "description": description,
             "allowed": choices, "reaction": values[code]}
            for code, (label, description, choices) in DEFAULTS.items()]


@contextmanager
def device_guard(options):
    try:
        yield
    except ValueError as exc:
        if str(exc) == "offline" or isinstance(exc.__cause__, ConnectionClosed):
            if options.get("device_offline") == "report":
                raise RuleHit({"code": "device_offline"}, "reported") from exc
        raise


async def trigger(code, options, tab, browser, url, *, failed_load=False):
    reaction = options.get(code, "off")
    if reaction == "off":
        raise ValueError(code)
    rule = {"code": code, "reaction": reaction}
    if failed_load:
        rule["failed_load"] = True
    await handle_hit(tab, browser, url, rule)
