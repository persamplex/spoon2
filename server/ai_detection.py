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
from api.reply import unique
from api.service import chat
from browser_tabs import command, configured_tab
from trace_log import trace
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


FEEDBACK = {
    "ai_invalid": "Invalid JSON, wrong control type or unknown ID. Use only the allowed IDs below.",
    "ai_empty": "No usable choice was returned. If options are hidden, select a listed opener.",
    "ai_changed": "The page changed. Discard old IDs and use this new scan.",
    "ai_partial": "Some visible controls were missed or failed checks. Include every matching control.",
}
MAX_RETRIES = 2


def prompt(kind, rows, depth, feedback=""):
    task = PROMPTS[kind]
    controls = []
    allowed = {}
    for row in rows:
        info = row["info"]
        allowed.setdefault(info["type"], []).append(info["id"])
        controls.append({**info, **(row.get("detail", {}) if feedback else {})})
    if kind in ("models", "thinking"):
        if set(allowed) == {"open"}:
            task += ' No options are visible yet. Return {"open":N} with a listed opener ID, or {} if unrelated.'
        elif set(allowed) == {"slider"} and len(rows) == 1:
            task += ' Identify the slider by its control ID, not its values. Return {"ids":[1]} or {} if unrelated.'
        else:
            task += MENU_TASK
    if feedback:
        task += " Previous validation: " + feedback + " Current IDs by type: " + json.dumps(allowed)
    return ("Classify UI controls. Use only actual numeric IDs from the data. Reply with one JSON object "
            "on one line, without Markdown, code fences or commentary. " + task + f" Menus already opened: {depth}. Data: "
            + json.dumps(controls, ensure_ascii=False, separators=(",", ":")))


def check_selection(kind, rows, selected):
    if not selected:
        raise ValueError("ai_empty")
    if kind == "models":
        models = {r["info"]["id"] for r in rows if r["info"]["type"] == "option" and r["info"].get("model")}
        if models and not models.issubset(selected):
            raise ValueError("ai_partial")
    if kind == "thinking":
        sliders = {r["info"]["id"] for r in rows if r["info"]["type"] == "slider"}
        if sliders and not sliders.intersection(selected):
            raise ValueError("ai_partial")


def decision(answer, rows, kind):
    raw = answer.strip()
    if raw.startswith("```") and raw.endswith("```"):
        raw = raw[3:-3].strip().removeprefix("json").strip()
    # Some chat UIs render the language header as a separate line above the JSON.
    raw = re.sub(r"^json\s+(?=\{)", "", raw, flags=re.I)
    # Markdown renderers may replace ASCII quotes around JSON property names.
    # Normalize only known keys. Values must still be valid JSON and numeric IDs.
    raw = re.sub(r'“(ids|open|editor|send|answer|error)”(?=\s*:)', r'"\1"', raw)
    try:
        result = json.loads(raw, object_pairs_hook=unique)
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
    if result.keys() - {"ids"}:
        raise ValueError("ai_invalid")
    ids = result.get("ids", [])
    if not isinstance(ids, list) or len(ids) > 32:
        raise ValueError("ai_invalid")
    return {i: get(i, ["option", "slider"] if kind == "thinking" else ["option"]) for i in ids}


async def inspect(browser, url, kind, path, document=None, opener=None, selected=None):
    # Auto may have just started refilling its idle pages. Wait before attaching,
    # never retry an operation once the tab has been acquired.
    if browser.operator_lock.locked():
        try:
            async with asyncio.timeout(8):
                async with browser.operator_lock:
                    pass
        except TimeoutError:
            raise ValueError("browser_busy") from None
    async with configured_tab(browser, url, open_missing=document is None) as tab:
        async def scan():
            args = dict(url=url, scan=dict(kind=kind, path=path, documentId=document, open=opener))
            if opener and selected:
                args["scan"]["opens"] = selected["open"]["info"].get("opens")
            reply = await command(tab[0], "Runtime.evaluate", {
                "expression": f"({MENU})({json.dumps(args)},({SCAN}))",
                "returnByValue": True, "awaitPromise": True}, tab[1])
            result = reply.get("result", {}).get("value")
            if not isinstance(result, dict):
                raise ValueError("ai_scan_failed")
            if result.get("error") == "thinking_unavailable":
                raise ValueError("thinking_unavailable")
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


async def select_controls(registry, browsers, uid, progress, kind, rows, depth, feedback):
    if kind == "thinking":
        sliders = [row for row in rows if row["info"]["type"] == "slider"]
        if len(sliders) == 1 and sliders[0]["info"].get("levels") == ["Instant", "Medium", "High"]:
            # The browser already read every level from a bound reasoning control.
            # This selection still goes through a fresh scan and verified_result.
            await progress("checking_levels")
            return {sliders[0]["info"]["id"]: sliders[0]}

    body = dict(model="auto", messages=[dict(role="user", content=prompt(kind, rows, depth, feedback))])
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
    try:
        selected = decision(answer, rows, kind)
        if selected:
            return selected
        raise ValueError("ai_empty")
    except ValueError as exc:
        # A bad reply cannot supply a click target. Only a sole, browser-identified
        # reasoning opener is eligible, and inspect checks it again before clicking.
        if (kind == "thinking" and not depth and len(rows) == 1
                and rows[0]["info"]["type"] == "open"
                and rows[0]["info"].get("opens") == "reasoning effort"):
            trace("ai.reasoning_opener", uid, reason=str(exc))
            return {"open": rows[0]}
        raise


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
    browser = connected_browser(browsers, device, shared=True)
    path, document = [], None
    retries, feedback = 0, ""
    while True:
        depth = len(path)
        await progress("rescanning" if depth or feedback else "scanning")
        snapshot = await inspect(browser, url, kind, path, document)
        document = snapshot["documentId"]
        rows = snapshot["candidates"]
        selected = {}
        try:
            selected = await select_controls(registry, browsers, uid, progress, kind, rows, depth, feedback)
            check_selection(kind, rows, selected)
            if "open" in selected:
                ref = selected["open"]["ref"]
                if depth >= 2 or ref in path:
                    raise ValueError("ai_invalid")
                await progress("opening")
                await inspect(browser, url, kind, path, document, ref, selected=selected)
                path.append(ref)
                feedback = ""
                await asyncio.sleep(.6)
                continue
            rechecked = await inspect(browser, url, kind, path, document, selected=selected)
            return verified_result(registry, device, url, kind, selected, rechecked, retries == MAX_RETRIES)
        except ValueError as exc:
            reason = str(exc)
            if reason not in FEEDBACK or retries >= MAX_RETRIES:
                raise
            retries += 1
            previous = [row["info"]["id"] for row in selected.values()]
            feedback = FEEDBACK[reason] + f" Previous selected IDs: {previous}."
            trace("ai.retry", uid, reason=reason, retry=retries, depth=depth, candidates=len(rows))
            await progress("retry_" + reason)
            await asyncio.sleep(.35)


def verified_result(registry, device, url, kind, selected, rechecked, last_attempt):
    def stable(row):
        return {**row, "info": dict(row["info"], id=None)}

    current = [stable(item) for item in rechecked["candidates"]]
    if any(stable(row) not in current for row in selected.values()):
        raise ValueError("ai_changed")
    if kind == "error":
        return {"selector": selected["error"]["selector"]}
    if kind == "chat":
        visible = {FIELDS[r["info"]["type"]] for r in rechecked["candidates"]}
        if not last_attempt and visible.difference(rechecked["passed"]):
            raise ValueError("ai_partial")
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
