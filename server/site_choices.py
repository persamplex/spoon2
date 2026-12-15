"""Shared, site-scoped model and reasoning menu paths. Never evaluate editor text."""
import thinking
import asyncio
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from browser_tabs import command, configured_tab
from site_action_learning import observe
from sites import action_context, connected_browser, KINDS

MENU = Path(__file__).with_name("menu.js").read_text()
CHOICE_ACTIONS = ("choice-list", "choice-map", "choice-save", "choice-delete", "choice-record", "choice-test")


def name_of(value):
    if not isinstance(value, str) or not value.isprintable() or not 1 <= len(value.strip()) <= 64:
        raise ValueError("invalid_name")
    if value.strip().casefold() == "default":
        raise ValueError("reserved_name")
    return value.strip()


def validate(steps):
    if not isinstance(steps, list) or not 1 <= len(steps) <= 8:
        raise ValueError("invalid_steps")
    for step in steps:
        if not isinstance(step, list) or len(step) not in (1, 2):
            raise ValueError("invalid_steps")
        if not all(isinstance(part, str) and 0 < len(part.strip()) <= 500 and part.isprintable() for part in step):
            raise ValueError("invalid_steps")
    return steps


def library(db, site, data):
    action = data["action"]
    where = " WHERE device_id=? AND url=? AND kind=?"
    if action == "choice-delete":
        db.execute("DELETE FROM site_choices" + where + " AND name=?", (*site, name_of(data.get("name"))))
    if action == "choice-save":
        previous = data.get("previous")
        items = data.get("items")
        if not isinstance(items, list) or not 1 <= len(items) <= 32 or not all(isinstance(i, dict) for i in items):
            raise ValueError("invalid_steps")
        if previous is not None:
            if len(items) != 1 or not db.execute("DELETE FROM site_choices" + where + " AND name=?",
                                                (*site, name_of(previous))).rowcount:
                raise ValueError("unknown_choice")
        count = db.execute("SELECT count(*) FROM site_choices" + where, site).fetchone()[0]
        updates = [item for item in items if "replaceSteps" in item]
        if count + len(items) - len(updates) > 64:
            raise ValueError("choice_limit")
        try:
            for item in items:
                if "replaceSteps" in item:
                    name = name_of(item.get("name"))
                    row = db.execute("SELECT steps FROM site_choices" + where + " AND name=?",
                                     (*site, name)).fetchone()
                    if not row or json.loads(row[0]) != validate(item["replaceSteps"]):
                        raise ValueError("choice_changed")
                    changed = db.execute("UPDATE site_choices SET steps=?" + where + " AND name=? AND steps=?",
                                         (json.dumps(validate(item.get("steps"))), *site, name, row[0]))
                    if not changed.rowcount:
                        raise ValueError("choice_changed")
                    continue
                db.execute("INSERT INTO site_choices VALUES (?,?,?,?,?)",
                           (*site, name_of(item.get("name")), json.dumps(validate(item.get("steps")))))
        except sqlite3.IntegrityError:
            raise ValueError("duplicate_choice") from None
    if site[2] == "thinking":
        if action == "choice-delete":
            db.execute("DELETE FROM thinking_map WHERE device_id=? AND url=? AND name=?", (*site[:2],data["name"]))
        if action == "choice-save" and previous is not None:
            db.execute("UPDATE thinking_map SET name=? WHERE device_id=? AND url=? AND name=?",
                       (name_of(items[0]["name"]),*site[:2],previous))
    rows = db.execute("SELECT name,steps FROM site_choices" + where + " ORDER BY rowid", site)
    result = {"items": [{"name": name, "steps": json.loads(steps)} for name, steps in rows]}
    names = [item["name"] for item in result["items"]]
    if action == "choice-map":
        if site[2] != "thinking":
            raise ValueError("invalid_kind")
        thinking.assign(db, site[:2], data, names)
    if site[2] == "thinking" and names:
        result["mapping"] = thinking.mapping(db,site[:2],names)
    return result


async def manage_choices(registry, browsers, data, ready):
    kind = data.get("kind")
    if kind not in ("models", "thinking"):
        raise ValueError("invalid_kind")
    with closing(registry.connect()) as db, db:
        device, url, _ = action_context(db, {**data, "kind": KINDS[0]})
        if data["action"] in ("choice-list", "choice-map", "choice-save", "choice-delete"):
            return library(db, (device, url, kind), data)
    record = data["action"] == "choice-record"
    steps = None if record else validate(data.get("steps"))
    browser = connected_browser(browsers, device)
    async with configured_tab(browser, url, open_missing=True) as tab:
        if record:
            if kind == "thinking":
                args = json.dumps({"url": url, "prepareThinking": True})
                reply = await command(tab[0], "Runtime.evaluate", {
                    "expression": f"({MENU})({args})", "awaitPromise": True, "returnByValue": True,
                }, tab[1])
                prepared = reply.get("result", {}).get("value")
                if isinstance(prepared, dict) and prepared.get("error") == "thinking_unavailable":
                    raise ValueError("thinking_unavailable")
            result = await observe(tab, url, MENU, ready)
            choices = result.get("choices")
            if not isinstance(choices, list) or not 1 <= len(choices) <= 32:
                raise ValueError("menu_timeout" if result.get("error") == "menu_timeout" else "ambiguous_selector")
            return {"items": [{"name": name_of(c.get("name")), "steps": validate(c.get("steps"))}
                              for c in choices if isinstance(c, dict) and str(c.get("name")).casefold() != "default"]}
        return await apply_steps(tab, url, steps)


async def apply_steps(tab, url, steps, *, diagnostics=None):
    socket, session = tab
    args = json.dumps({"url": url, "steps": steps})
    async with asyncio.timeout(18):
        reply = await command(socket, "Runtime.evaluate", {
            "expression": f"({MENU})({args})", "awaitPromise": True, "returnByValue": True,
        }, session)
    result = reply.get("result", {}).get("value")
    if diagnostics is not None and isinstance(result,dict):
        resets = result.get("resets")
        if type(resets) is int and 0 <= resets <= 4:
            diagnostics["range_resets"] = resets
        if result.get("detail") in ("range_invalid","range_unstable"):
            diagnostics["menu_detail"] = result["detail"]
    if not isinstance(result, dict) or result.get("ok") is not True:
        if diagnostics is not None and isinstance(result,dict):
            if result.get("error") in ("wrong_tab","invalid_selector","ambiguous_selector","option_missing"):
                diagnostics["reason"] = result["error"]
            if type(result.get("step")) is int and 1 <= result["step"] <= len(steps):
                diagnostics["menu_step"] = result["step"]
        raise ValueError("option_missing")
    return {"ok": True}
