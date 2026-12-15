"""Find selectors from one user-driven chat turn without collecting chat text."""
import asyncio
import json
import secrets
from pathlib import Path

from websockets.exceptions import ConnectionClosed

from browser_tabs import command, configured_tab
from site_browser_actions import KINDS, evaluate, validate_selector

LEARN = Path(__file__).with_name("chat_learning.js").read_text(encoding="utf-8").strip()


async def install_observer(socket, session, url, key, result_key, script):
    expected = f"new URL({json.dumps(url)}).origin"
    args = json.dumps({"url": url, "key": key})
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


async def learn_chat(browser, url, on_ready=None):
    async with configured_tab(browser, url, open_missing=True) as tab:
        result = await observe(tab, url, LEARN, on_ready)
        selectors = result.get("selectors")
        if not isinstance(selectors, dict):
            raise ValueError("browser_command_failed")
        passed = {}
        for kind in KINDS:
            if kind not in selectors:
                continue
            selector = validate_selector(selectors[kind])
            try:
                await evaluate(tab, {"url": url, "kind": kind, "selector": selector, "check": True})
            except ValueError as error:
                if str(error) not in ("ambiguous_selector", "element_missing", "element_unavailable"):
                    raise
            else:
                passed[kind] = selector
        return passed


async def observe(tab, url, script, on_ready):
    socket, session = tab
    key = "__spoon_learning_" + secrets.token_hex(12)
    result_key = json.dumps(key + "_result")
    try:
        await install_observer(socket, session, url, key, result_key, script)
        if on_ready:
            await on_ready()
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
