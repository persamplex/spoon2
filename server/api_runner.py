"""A single browser transaction from tab creation through cleanup."""
import asyncio
from contextlib import asynccontextmanager, suppress
from types import SimpleNamespace
from time import monotonic

from websockets.exceptions import ConnectionClosed

from browser_tabs import attached, command, pages, web_origin
from site_browser_actions import evaluate
from site_choices import apply_steps
from sites import connected_browser
from system_rules import REPLY_TIMEOUT, device_guard, trigger


@asynccontextmanager
async def request_tab(browser, url):
    socket = browser.socket
    created = await command(socket, "Target.createTarget", {"url": url, "background": True})
    target = created["targetId"]
    try:
        async with attached(socket, target) as tab:
            yield tab
    finally:
        with suppress(TimeoutError, ConnectionClosed, ValueError, KeyError):
            async with asyncio.timeout(3):
                current = (await pages(browser)).get(target)
                if current and web_origin(current["url"]) == web_origin(url):
                    await command(socket, "Target.closeTarget", {"targetId":target})


async def wait_control(run, kind, timeout, **fields):
    until = monotonic() + timeout
    while True:
        try:
            return await run(kind, **fields)
        except ValueError as exc:
            # Retry only explicit pre-click failures, never a lost acknowledgement.
            if str(exc) not in ("element_missing","element_unavailable") or monotonic() >= until:
                raise
            await asyncio.sleep(.2)


async def receive(run, tab, context, url, system, baseline):
    deadline = monotonic() + REPLY_TIMEOUT
    last, since = "", monotonic()
    while monotonic() < deadline:
        try:
            value = (await run("answer-box", final=True)).get("answer", "").strip()
        except ValueError as exc:
            if str(exc) not in ("element_missing","element_unavailable"):
                raise
            value = ""
        if value != last:
            last, since = value, monotonic()
        if value and value != baseline and monotonic() - since >= 1.25:
            return value
        await asyncio.sleep(.2)
    if last and last != baseline:
        raise ValueError("answer_incomplete")
    await trigger("no_reply", system, tab, context, url)


async def execute(browsers, prompt, *, site, selectors, paths, rules, system):
    device, url = site
    with device_guard(system):
        browser = connected_browser(browsers, device)
        async with browser.operator_lock, request_tab(browser, url) as tab:
            # Use a per-site cooldown without replacing the panel's own tab mapping.
            context = SimpleNamespace(action_tabs={url.split("#",1)[0]:"api:"+url},
                                      recovery_until=browser.recovery_until)

            async def run(kind, **fields):
                return await evaluate(tab, dict(url=url,kind=kind,selector=selectors[kind],**fields),
                                      browser=context, rules=rules, system=system)

            socket, session = tab
            for _ in range(50):
                frame = (await command(socket,"Page.getFrameTree",{},session))["frameTree"]["frame"]
                if frame.get("unreachableUrl") or frame["url"] != "about:blank":
                    break
                await asyncio.sleep(.2)
            await wait_control(run, "input-box", 12, check=True)
            for path in paths:
                if path:
                    await apply_steps(tab, url, path)
            try:
                baseline = (await run("answer-box")).get("answer","").strip()
            except ValueError as exc:
                if str(exc) not in ("element_missing","element_unavailable"):
                    raise
                baseline = ""
            await run("input-box", message=prompt, requireEmpty=True, verifyInput=True)
            await wait_control(run, "send-button", 4)
            return await receive(run, tab, context, url, system, baseline)
