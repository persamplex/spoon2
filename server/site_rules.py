"""Per-site error detectors and a bounded set of recovery actions."""
import asyncio
import json
import sqlite3
from time import monotonic
from urllib.parse import urlsplit

from browser_tabs import command, configured_tab, web_origin

ACTIONS = ("report", "reload", "clear_reload", "sign_out")
COOLDOWN = 60


def install_rules(db):
    legacy = any(row["name"] == "selector" for row in db.execute("PRAGMA table_info(site_rules)"))
    db.execute("SAVEPOINT split_errors")
    if legacy:
        db.execute("ALTER TABLE site_rules RENAME TO original_rules")
    db.execute("""CREATE TABLE IF NOT EXISTS site_errors (
        device_id TEXT NOT NULL, url TEXT NOT NULL, code TEXT NOT NULL, selector TEXT NOT NULL,
        PRIMARY KEY (device_id, url, code),
        FOREIGN KEY (device_id, url) REFERENCES sites(device_id, url) ON DELETE CASCADE)""")
    db.execute("""CREATE TABLE IF NOT EXISTS site_rules (
        device_id TEXT NOT NULL, url TEXT NOT NULL, code TEXT NOT NULL, reaction TEXT NOT NULL,
        PRIMARY KEY (device_id, url, code),
        FOREIGN KEY (device_id, url, code) REFERENCES site_errors(device_id, url, code)
        ON UPDATE CASCADE ON DELETE CASCADE)""")
    db.execute("""CREATE TABLE IF NOT EXISTS system_rules (
        device_id TEXT NOT NULL, url TEXT NOT NULL, code TEXT NOT NULL, reaction TEXT NOT NULL,
        PRIMARY KEY (device_id, url, code),
        FOREIGN KEY (device_id,url) REFERENCES sites(device_id,url) ON DELETE CASCADE)""")
    if legacy:
        db.execute("INSERT INTO site_errors SELECT device_id,url,code,selector FROM original_rules ORDER BY rowid")
        db.execute("INSERT INTO site_rules SELECT device_id,url,code,reaction FROM original_rules ORDER BY rowid")
        db.execute("DROP TABLE original_rules")
    db.execute("DELETE FROM system_rules WHERE reaction='off'")
    for table in ("site_rules", "system_rules"):
        if not any(row["name"] == "position" for row in db.execute(f"PRAGMA table_info({table})")):
            db.execute(f"ALTER TABLE {table} ADD COLUMN position INTEGER NOT NULL DEFAULT 0")
            db.execute(f"UPDATE {table} SET position=rowid")
    db.execute("RELEASE split_errors")


def read_rules(db, site):
    return [dict(row) for row in db.execute("""
        SELECT code, selector, reaction FROM site_rules r JOIN site_errors USING(device_id,url,code)
        WHERE device_id=? AND url=? ORDER BY r.position,r.rowid""", site)]


def read_config(db, site):
    errors = [dict(row) for row in db.execute(
        "SELECT code,selector FROM site_errors WHERE device_id=? AND url=? ORDER BY rowid", site)]
    rows = db.execute("""
        SELECT code,reaction,0 AS sys,position FROM site_rules WHERE device_id=? AND url=?
        UNION ALL
        SELECT code,reaction,1,position FROM system_rules WHERE device_id=? AND url=?
        ORDER BY position,sys,code""", site * 2)
    rules = [{"code": r["code"], "reaction": r["reaction"], **({"system": True} if r["sys"] else {})}
             for r in rows]
    return {"errors": errors, "rules": rules}


def reorder(db, site, order):
    rules = read_config(db, site)["rules"]
    keys = {("system:" if r.get("system") else "css:") + r["code"]: r for r in rules}
    if not isinstance(order, list) or len(order) != len(keys) or not all(isinstance(k, str) for k in order) or set(order) != keys.keys():
        raise ValueError("invalid_order")
    for position, key in enumerate(order, 1):
        rule = keys[key]
        table = "system_rules" if rule.get("system") else "site_rules"
        db.execute(f"UPDATE {table} SET position=? WHERE device_id=? AND url=? AND code=?",
                   (position, *site, rule["code"]))


def save_rule(db, site, code, reaction, edit, system):
    table = "system_rules" if system else "site_rules"
    if edit:
        if not db.execute(f"UPDATE {table} SET reaction=? WHERE device_id=? AND url=? AND code=?",
                          (reaction, *site, code)).rowcount:
            raise ValueError("unknown_rule")
        return
    position = db.execute("""SELECT 1 + max(
        coalesce((SELECT max(position) FROM site_rules WHERE device_id=? AND url=?),0),
        coalesce((SELECT max(position) FROM system_rules WHERE device_id=? AND url=?),0))""", site * 2).fetchone()[0]
    try:
        db.execute(f"INSERT INTO {table} (device_id,url,code,reaction,position) VALUES (?,?,?,?,?)",
                   (*site, code, reaction, position))
    except sqlite3.IntegrityError:
        raise ValueError("duplicate_rule") from None


def error_name(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 64 or not value.replace("\u200c", "").isprintable():
        raise ValueError("invalid_code")
    return value.strip()


def update_rules(db, site, data):
    action = data["action"]
    if action == "rule-order":
        reorder(db, site, data.get("order"))
        return read_config(db, site)
    code = error_name(data.get("code"))
    where = " WHERE device_id=? AND url=? AND code=?"
    if action == "error-save":
        selector = data.get("selector")
        if not isinstance(selector, str) or not 1 <= len(selector.strip()) <= 500:
            raise ValueError("invalid_selector")
        previous = data.get("previous")
        try:
            if previous is not None:
                if not db.execute("UPDATE site_errors SET code=?,selector=?" + where,
                                  (code, selector.strip(), *site, error_name(previous))).rowcount:
                    raise ValueError("unknown_error")
            else:
                if len(read_config(db, site)["errors"]) >= 20:
                    raise ValueError("error_limit")
                db.execute("INSERT INTO site_errors VALUES (?,?,?,?)", (*site, code, selector.strip()))
        except sqlite3.IntegrityError:
            raise ValueError("duplicate_code") from None
    elif action == "error-delete":
        if db.execute("SELECT 1 FROM site_rules" + where, (*site, code)).fetchone() and data.get("cascade") is not True:
            raise ValueError("linked_rule")
        db.execute("DELETE FROM site_errors" + where, (*site, code))
    elif action == "rule-delete":
        table = "system_rules" if data.get("system") is True else "site_rules"
        db.execute(f"DELETE FROM {table}" + where, (*site, code))
    elif action == "rule-save":
        if not db.execute("SELECT 1 FROM site_errors" + where, (*site, code)).fetchone():
            raise ValueError("unknown_error")
        reaction = data.get("reaction")
        if reaction not in ACTIONS:
            raise ValueError("invalid_reaction")
        if reaction == "sign_out" and data.get("confirmSignOut") is not True:
            raise ValueError("confirmation_required")
        save_rule(db, site, code, reaction, data.get("edit") is True, system=False)
    else:
        raise ValueError("invalid_action")
    return read_config(db, site)


# Only indexes cross the wire on a match. CSS is always passed as JSON data.
DETECT = r"""(url, selectors, offset = 0) => {
  if (location.origin !== new URL(url).origin) return {error:"wrong_tab"};
  try {
    const hit = selectors.findIndex(css => [...document.querySelectorAll(css)].some(el =>
      el.getClientRects().length && el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true})));
    return hit < 0 ? null : {hit:hit + offset};
  } catch { return {error:"invalid_selector"}; }
}"""


def detection(url, rules, offset=0):
    selectors = [rule["selector"] for rule in rules]
    return f"({DETECT})({json.dumps(url)}, {json.dumps(selectors)}, {offset})"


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
            if rule.get("failed_load"):
                frame = (await command(socket, "Page.getFrameTree", {}, session))["frameTree"]["frame"]
                if not frame.get("unreachableUrl") or web_origin(frame["unreachableUrl"]) != web_origin(url):
                    raise ValueError("wrong_tab")
                await command(socket, "Page.reload", {"loaderId": frame["loaderId"]}, session)
                raise RuleHit(rule, "reload")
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
    except RuleHit:
        raise
    except (TimeoutError, KeyError, ValueError):
        ok = False
    raise RuleHit(rule, rule["reaction"] if ok else "recovery_failed")
