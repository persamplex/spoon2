"""Optional conditions are independent of saved CSS detectors."""
from contextlib import contextmanager

from websockets.exceptions import ConnectionClosed

from site_rules import RuleHit, handle_hit, save_rule, read_config

REPLY_TIMEOUT = 28
CONDITIONS = {
    "no_reply": ("No reply", "No new reply within 28 seconds of sending.", ("report", "reload", "clear_reload")),
    "site_unavailable": ("Site unavailable", "Chrome failed to load this site or the browser is offline.", ("report", "reload")),
    "device_offline": ("Device offline", "The device bridge is disconnected. Reconnect it to resume.", ("report",)),
}


def settings(db, site):
    rules = read_config(db, site)["rules"]
    options = {}
    css_count = 0
    for rule in rules:
        if not rule.get("system"):
            css_count += 1
            continue
        options[rule["code"]] = rule["reaction"]
        if rule["code"] == "site_unavailable":
            options["css_before_load_error"] = css_count
    return options


def configure(db, site, data):
    if data["action"] == "rule-system-save":
        code, reaction = data.get("code"), data.get("reaction")
        if not isinstance(code, str) or code not in CONDITIONS or reaction not in CONDITIONS[code][2]:
            raise ValueError("invalid_reaction")
        save_rule(db, site, code, reaction, data.get("edit") is True, system=True)
    return [{"code": code, "label": label, "description": description, "allowed": choices}
            for code, (label, description, choices) in CONDITIONS.items()]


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
