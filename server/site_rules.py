"""Per-site error detectors and a bounded set of recovery actions."""
import asyncio
import json
import re
from time import monotonic
from urllib.parse import urlsplit

from browser_tabs import command, configured_tab

ACTIONS = ("report", "reload", "clear_reload", "sign_out")
COOLDOWN = 60


def read_rules(db, site):
    return [dict(row) for row in db.execute(
        "SELECT code, selector, reaction FROM site_rules WHERE device_id=? AND url=? ORDER BY rowid", site)]


def update_rules(db, site, data):
    action = data["action"]
    if action == "rule-list":
        return read_rules(db, site)
    code = data.get("code")
    if not isinstance(code, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", code):
        raise ValueError("invalid_code")
    if action == "rule-delete":
        db.execute("DELETE FROM site_rules WHERE device_id=? AND url=? AND code=?", (*site, code))
    else:
        reaction, selector = data.get("reaction"), data.get("selector")
        if reaction not in ACTIONS:
            raise ValueError("invalid_reaction")
        if reaction == "sign_out" and data.get("confirmSignOut") is not True:
            raise ValueError("confirmation_required")
        if not isinstance(selector, str) or not 1 <= len(selector.strip()) <= 500:
            raise ValueError("invalid_selector")
        rules = read_rules(db, site)
        exists = any(rule["code"] == code for rule in rules)
        if exists and not data.get("edit"):
            raise ValueError("duplicate_code")
        if not exists and len(rules) >= 20:
            raise ValueError("rule_limit")
        db.execute("""INSERT INTO site_rules VALUES (?, ?, ?, ?, ?)
                      ON CONFLICT(device_id,url,code) DO UPDATE SET
                      selector=excluded.selector, reaction=excluded.reaction""",
                   (*site, code, selector.strip(), reaction))
    return read_rules(db, site)


# Only indexes cross the wire on a match. CSS is always passed as JSON data.
DETECT = r"""(url, selectors) => {
  if (location.origin !== new URL(url).origin) return {error:"wrong_tab"};
  try {
    const hit = selectors.findIndex(css => [...document.querySelectorAll(css)].some(el =>
      el.getClientRects().length && el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true})));
    return hit < 0 ? null : {hit};
  } catch { return {error:"invalid_selector"}; }
}"""


def detection(url, rules):
    selectors = [rule["selector"] for rule in rules]
    return f"({DETECT})({json.dumps(url)}, {json.dumps(selectors)})"


async def test_selector(browser, url, selector):
    async with configured_tab(browser, url) as (socket, session), asyncio.timeout(3):
        reply = await command(socket, "Runtime.evaluate", {
            "expression": detection(url, [{"selector": selector}]) + " || {hit:-1}",
            "returnByValue": True, "timeout": 1000,
        }, session)
    result = reply["result"].get("value", {})
    if result.get("error") in ("wrong_tab", "invalid_selector"):
        raise ValueError(result["error"])
    if "hit" not in result:
        raise ValueError("browser_command_failed")
    return {"visible": result["hit"] == 0}


class RuleHit(ValueError):
    def __init__(self, rule, outcome):
        super().__init__("site_rule")
        self.details = {"code": rule["code"], "outcome": outcome}


RECOVER = """async (url, reaction) => {
  if (location.origin !== new URL(url).origin) return false;
  if (reaction === "sign_out") sessionStorage.clear();
  if (reaction === "clear_reload") {
    const names = await caches.keys();
    await Promise.all(names.map(name => caches.delete(name)));
  }
  location.reload();
  return true;
}"""


async def handle_hit(tab, browser, url, rule):
    if rule["reaction"] == "report":
        raise RuleHit(rule, "reported")
    target = browser.action_tabs.get(url.split("#", 1)[0])
    now = monotonic()
    if not target or browser.recovery_until.get(target, 0) > now:
        raise RuleHit(rule, "cooldown")
    browser.recovery_until[target] = now + COOLDOWN
    socket, session = tab
    reaction = rule["reaction"]
    expr = f"({RECOVER})({json.dumps(url)}, {json.dumps(reaction)})"
    try:
        async with asyncio.timeout(5):
            if reaction == "sign_out":
                # Never read cookies or use a browser-wide clear operation.
                parts = urlsplit(url)
                await command(socket, "Storage.clearDataForOrigin", {
                    "origin": f"{parts.scheme}://{parts.netloc}", "storageTypes": "cookies,local_storage",
                }, session)
            reply = await command(socket, "Runtime.evaluate", {
                "expression": expr, "awaitPromise": True, "returnByValue": True,
            }, session)
            ok = reply["result"].get("value") is True
    except (TimeoutError, KeyError, ValueError):
        ok = False
    raise RuleHit(rule, rule["reaction"] if ok else "recovery_failed")
