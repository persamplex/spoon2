"""Find selectors from one automatic or user-driven chat turn without collecting chat text."""
import asyncio
import json
import secrets
from pathlib import Path

from websockets.exceptions import ConnectionClosed

from browser_tabs import command, configured_tab
from site_browser_actions import KINDS, challenge_message, evaluate, validate_selector

LEARN = Path(__file__).with_name("chat_learning.js").read_text(encoding="utf-8").strip()


async def install_observer(socket, session, url, key, result_key, script, challenge=None):
    expected = f"new URL({json.dumps(url)}).origin"
    args = json.dumps({"url": url, "key": key, "challenge": challenge})
    expression = (
        f'location.origin === {expected} && document.readyState !== "loading" && '
        f'Boolean(globalThis[{result_key}] = ({script})({args}))'
    )
    try:
        async with asyncio.timeout(9):
            while True:
                ready = await command(socket, "Runtime.evaluate", {
                    "expression": expression, "returnByValue": True,
                }, session)
                if ready.get("result", {}).get("value") is True:
                    return
                await asyncio.sleep(.2)
    except TimeoutError:
        raise ValueError("site_not_ready") from None


async def probe(tab, url, key, challenge, browser, rules, system):
    socket, session = tab

    async def find(phase, seconds):
        deadline = asyncio.get_running_loop().time() + seconds
        while True:
            result = await command(socket, "Runtime.evaluate", {
                "expression": f"globalThis[{json.dumps(key)}]?.probe({json.dumps(phase)})",
                "returnByValue": True,
            }, session)
            css = result.get("result", {}).get("value")
            if css:
                return validate_selector(css)
            if asyncio.get_running_loop().time() >= deadline:
                raise ValueError("missing_" + phase)
            await asyncio.sleep(.2)

    async def run(kind, selector, **fields):
        return await evaluate(tab, dict(url=url, kind=kind, selector=selector, **fields),
                              browser=browser, rules=rules, system=system)

    editor = await find("input", 9)
    message = challenge_message(challenge)
    await run("input-box", editor, message=message, requireEmpty=True)
    await asyncio.sleep(.25)
    try:
        send = await find("send-button", 3)
    except ValueError as exc:
        if str(exc) == "missing_send-button":
            await run("input-box", editor, undoProbe=message)
        raise
    await run("send-button", send, message=message, composer=editor)


async def learn_chat(browser, url, on_ready=None, *, automatic=False, rules=(), system=None):
    async with configured_tab(browser, url, open_missing=True) as tab:
        challenge = str(100000 + secrets.randbelow(900000)) if automatic else None
        async def prepare(key):
            await probe(tab, url, key, challenge, browser, rules, system)
            if on_ready:
                await on_ready("auto_detect_sent")
        result = await observe(tab, url, LEARN, on_ready, challenge, prepare if automatic else None)
        selectors = result.get("selectors")
        if not isinstance(selectors, dict):
            raise ValueError("browser_command_failed")
        if automatic and on_ready and "answer-box" in selectors:
            await on_ready("auto_detect_checking")
        passed = {}
        for kind in KINDS:
            if kind not in selectors:
                continue
            selector = validate_selector(selectors[kind])
            if kind == "send-button":
                # Captured while actionable. Some sites replace Send with Stop or remove it.
                passed[kind] = selector
                continue
            try:
                await evaluate(tab, {"url": url, "kind": kind, "selector": selector, "check": True})
            except ValueError as error:
                if str(error) not in ("ambiguous_selector", "element_missing", "element_unavailable"):
                    raise
            else:
                passed[kind] = selector
        if automatic:
            if len(passed) != len(KINDS):
                raise ValueError("answer_not_verified")
            await asyncio.sleep(.4)
            reply = await evaluate(tab, dict(url=url, kind="answer-box", selector=passed["answer-box"], final=True),
                                   browser=browser, rules=rules, system=system)
            if reply.get("answer", "").strip() != challenge:
                raise ValueError("answer_not_verified")
        return passed


async def observe(tab, url, script, on_ready, challenge=None, prepare=None):
    socket, session = tab
    key = "__spoon_learning_" + secrets.token_hex(12)
    result_key = json.dumps(key + "_result")
    try:
        await install_observer(socket, session, url, key, result_key, script, challenge)
        if on_ready:
            await on_ready()
        if prepare:
            await prepare(key)
        async with asyncio.timeout(49):
            reply = await command(socket, "Runtime.evaluate", {
                "expression": f"globalThis[{result_key}]", "awaitPromise": True, "returnByValue": True,
            }, session)
    finally:
        try:
            async with asyncio.timeout(1):
                await command(socket, "Runtime.evaluate", {
                    "expression": f"globalThis[{json.dumps(key)}]?.(); delete globalThis[{result_key}];",
                }, session)
        except (ConnectionClosed, TimeoutError, ValueError, KeyError):
            # The page's deadline also removes listeners after a disconnected session.
            pass
    result = reply.get("result", {}).get("value")
    if not isinstance(result, dict):
        raise ValueError("browser_command_failed")
    if result.get("error") == "wrong_tab":
        raise ValueError("wrong_tab")
    return result
