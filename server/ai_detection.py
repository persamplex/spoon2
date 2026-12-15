"""Panel-only discovery. Models select local candidates, never executable code."""
import asyncio
from contextlib import closing
import json
import re
import secrets
from time import time
from pathlib import Path

from api.catalog import routes
from api.protocol import Problem
from api.service import chat
from browser_tabs import command, configured_tab
from site_choices import MENU, name_of, validate
from sites import KINDS, action_context, connected_browser, check_signature
from site_browser_actions import evaluate

SCAN = Path(__file__).with_name("ai_scan.js").read_text()
PROMPTS = {
    "chat": 'Identify the chat editor, its send button (not voice or copy), and latest assistant answer body. '
            'Prefer composer controls and answer prose. Return {"editor":1,"send":2,"answer":3}. Omit uncertain fields.',
    "error": 'Find a visible failure, rate limit or warning alert, not a normal status. Return {"error":1} or {}.',
    "models": 'Find selectable AI model entries, not reasoning levels. Prefer menuitemradio or options. ',
    "thinking": 'Find reasoning effort or thinking levels, not models. Prefer a power slider if present. ',
}
MENU_TASK = ('Return {"ids":[1,2]} for all matching options or the slider. If necessary return {"open":1} '
             'for a relevant menu opener to inspect its contents. Return {} if none.')
FIELDS = dict(zip(("editor", "send", "answer"), KINDS))


def prompt(kind, rows, depth):
    task = PROMPTS[kind] + (MENU_TASK if kind in ("models", "thinking") else "")
    return ("Classify UI controls. Use only actual numeric IDs from the data. Reply with one JSON object "
            "on one line, without Markdown, code fences or commentary. " + task + f" Menus already opened: {depth}. Data: "
            + json.dumps([row["info"] for row in rows], ensure_ascii=False, separators=(",", ":")))


def decision(answer, rows, kind):
    raw = answer.strip()
    if raw.startswith("```") and raw.endswith("```"):
        raw = raw[3:-3].strip().removeprefix("json").strip()
    # Some chat UIs render the language header as a separate line above the JSON.
    raw = re.sub(r"^json\s+(?=\{)", "", raw, flags=re.I)
    try:
        result = json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError("ai_invalid") from None
    if not isinstance(result, dict):
        raise ValueError("ai_invalid")

    def get(index, allowed):
        if type(index) is not int or not 1 <= index <= len(rows):
            raise ValueError("ai_invalid")
        row = rows[index-1]
        if row["info"]["type"] not in allowed:
            raise ValueError("ai_invalid")
        return row

    if kind in ("chat", "error"):
        fields = FIELDS if kind == "chat" else {"error": "error"}
        return {key: get(result[name], [name]) for name, key in fields.items() if name in result}
    if set(result) == {"open"}:
        return {"open": get(result["open"], ["open"])}
    ids = result.get("ids", [])
    if not isinstance(ids, list) or len(ids) > 32:
        raise ValueError("ai_invalid")
    return {i: get(i, ["option", "slider"] if kind == "thinking" else ["option"]) for i in ids}


async def inspect(browser, url, kind, path, document=None, opener=None, selected=None):
    async with configured_tab(browser, url, open_missing=document is None) as tab:
        async def scan():
            args = dict(url=url, scan=dict(kind=kind, path=path, documentId=document, open=opener))
            reply = await command(tab[0], "Runtime.evaluate", {
                "expression": f"({MENU})({json.dumps(args)},({SCAN}))",
                "returnByValue": True, "awaitPromise": True}, tab[1])
            result = reply.get("result", {}).get("value")
            if not isinstance(result, dict):
                raise ValueError("ai_scan_failed")
            return result

        for attempt in range(12):
            result = await scan()
            if result.get("opened") or result.get("candidates"):
                if kind != "chat":
                    return result
                return await inspect_chat(tab, url, result, scan, selected)
            if document or kind == "error" and attempt >= 4:
                break
            await asyncio.sleep(.35)
        raise ValueError("ai_changed" if document else "ai_empty")


async def inspect_chat(tab, url, result, scan, selected):
    rows = result["candidates"]
    editors = [r for r in rows if r["info"]["type"] == "editor"]
    probe = None
    try:
        # Some composers replace Voice with Send only while text is present.
        if len(editors) == 1 and not any(r["info"]["type"] == "send" for r in rows):
            editor = editors[0]
            info = editor["info"]
            if info["composer"] or {"prompt", "composer", "chat"} & set(info["words"]):
                fields = dict(url=url, kind="input-box", selector=editor["selector"])
                marker = "Spoon2-" + secrets.token_hex(5)
                try:
                    probe = dict(fields, undoProbe=marker)
                    await evaluate(tab, dict(fields, requireEmpty=True, message=marker))
                except ValueError as exc:
                    if str(exc) != "input_not_empty":
                        raise
                    probe = None
                if probe:
                    for delay in (.2, .35, .55):
                        await asyncio.sleep(delay)
                        updated = await scan()
                        if any(r["info"]["type"] == "send" for r in updated.get("candidates", [])):
                            result = updated
                            break
        if selected:
            result["passed"] = []
            for field, row in selected.items():
                try:
                    await evaluate(tab, dict(url=url, kind=field, selector=row["selector"], check=True))
                    result["passed"].append(field)
                except ValueError as exc:
                    if str(exc) not in ("ambiguous_selector", "element_missing", "element_unavailable"):
                        raise
        return result
    finally:
        if probe:
            await evaluate(tab, probe)


async def detect(registry, browsers, data, uid, progress):
    kind = data.get("kind")
    if not isinstance(kind, str) or kind not in PROMPTS:
        raise ValueError("invalid_action")
    await progress("checking")
    with closing(registry.connect()) as db:
        device, url, _ = action_context(db, dict(data, kind=KINDS[0]))
        available = list(routes(db, None))
        if not available:
            raise ValueError("ai_unverified")
        if not any(b.device.id == route[0][0] for _, route in available for b in browsers):
            raise ValueError("ai_offline")
    browser = connected_browser(browsers, device)
    path, document = [], None
    for depth in range(3):
        await progress("scanning" if not depth else "rescanning")
        snapshot = await inspect(browser, url, kind, path, document)
        document = snapshot["documentId"]
        rows = snapshot["candidates"]
        body = dict(model="auto", messages=[dict(role="user", content=prompt(kind, rows, depth))])
        await progress("sending")
        # No operator lock while Auto uses a separate tab on the same browser.
        try:
            answer = await chat(registry, browsers, body, ("ai-detection", None), uid, None,
                                on_sent=lambda: progress("reading"))
        except TimeoutError:
            raise ValueError("ai_timeout") from None
        except ValueError as exc:
            if str(exc) in ("no_reply", "answer_incomplete"):
                raise ValueError("ai_" + str(exc)) from None
            raise ValueError("ai_request_failed") from None
        except Problem:
            raise ValueError("ai_request_failed") from None
        await progress("validating")
        selected = decision(answer, rows, kind)
        if not selected:
            raise ValueError("ai_empty")
        if "open" in selected:
            ref = selected["open"]["ref"]
            if depth == 2 or ref in path:
                raise ValueError("ai_empty")
            await progress("opening")
            await inspect(browser, url, kind, path, document, ref)
            path.append(ref)
            await asyncio.sleep(.6)
            continue
        rechecked = await inspect(browser, url, kind, path, document, selected=selected)
        fresh = rechecked["candidates"]
        def stable(row):
            return {**row, "info": dict(row["info"], id=None)}

        current = [stable(item) for item in fresh]
        if any(stable(row) not in current for row in selected.values()):
            raise ValueError("ai_changed")
        if kind == "error":
            return {"selector": selected["error"]["selector"]}
        if kind == "chat":
            selectors = {field: row["selector"] for field, row in selected.items()}
            expires = int(time()) + 600
            proofs = {field: f"{expires}." + check_signature(registry, expires, (device, url, field), selectors[field])
                      for field in rechecked["passed"]}
            return dict(selectors=selectors, proofs=proofs)
        items = {}
        for row in selected.values():
            for option in row["choices"]:
                if option["name"].casefold() == "default":
                    continue
                name = name_of(option["name"])
                items[name.casefold()] = dict(name=name, steps=validate(option["steps"]))
        if not items:
            raise ValueError("ai_empty")
        return {"items": list(items.values())[:32]}
