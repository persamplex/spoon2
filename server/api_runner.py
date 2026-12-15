"""Serialized browser turns shared by the API and Playground."""
import asyncio
from types import SimpleNamespace
from time import monotonic

from api_catalog import digest
from api_memory import continuation, remember, request_tab
from api_protocol import render
from api_reply import CORRECT, FORMAT, Output, decode, partial
from browser_tabs import attached, command, pages, web_origin
from site_browser_actions import evaluate
from site_choices import apply_steps
from sites import connected_browser
from system_rules import REPLY_TIMEOUT, device_guard, trigger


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


async def snapshot(run):
    try:
        return await run("answer-box",snapshot=True)
    except ValueError as exc:
        if str(exc) not in ("element_missing","element_unavailable"):
            raise
        return dict(answer="",count=0,busy=False)


async def exchange(run, tab, context, url, system, before, message, output, prefs):
    await run("input-box", message=message, requireEmpty=True, verifyInput=True)
    await wait_control(run, "send-button", 4)
    deadline = monotonic() + REPLY_TIMEOUT
    last, since = "", monotonic()
    while monotonic() < deadline:
        current = await snapshot(run)
        raw = current["answer"]
        if raw != last:
            last, since = raw, monotonic()
        if raw.strip() and (raw != before["answer"] or current["count"] > before["count"]):
            if prefs["live"]:
                await output.write(partial(raw) if prefs["structured"] else raw)
            valid = prefs["structured"] and decode(raw)
            if not current["busy"] and monotonic() - since >= (.35 if valid else 1.25):
                return current
        await asyncio.sleep(.15)
    if last and last != before["answer"]:
        raise ValueError("answer_incomplete")
    await trigger("no_reply",system,tab,context,url)


async def execute(browsers, latest, *, site, selectors, paths, rules, system, turns, prefs, scope, emit):
    device, url = site
    output = Output(emit)
    with device_guard(system):
        browser = connected_browser(browsers, device)
        async with browser.operator_lock:
            context = SimpleNamespace(action_tabs={url.split("#",1)[0]:"api:"+url},
                                      recovery_until=browser.recovery_until)

            async def run(kind, **fields):
                return await evaluate(tab, dict(url=url,kind=kind,selector=selectors[kind],**fields),
                                      browser=context, rules=rules, system=system)

            target, offset, previous = continuation(browser,scope,turns) if prefs["memory"] else (None,0,None)
            if target:
                page = (await pages(browser)).get(target)
                if page and web_origin(page["url"]) == web_origin(url):
                    async with attached(browser.socket,target) as tab:
                        check = await snapshot(run)
                        if check["busy"] or digest(check["answer"]) != previous:
                            target = None
                else:
                    target = None
            reuse = bool(target)
            async with request_tab(browser,url,target) as (target,tab):
                socket, session = tab
                for _ in range(50):
                    frame = (await command(socket,"Page.getFrameTree",{},session))["frameTree"]["frame"]
                    if frame.get("unreachableUrl") or frame["url"] != "about:blank":
                        break
                    await asyncio.sleep(.2)
                await wait_control(run,"input-box",12,check=True)
                if not reuse:
                    for path in paths:
                        if path:
                            await apply_steps(tab,url,path)
                before = await snapshot(run)
                if reuse and digest(before["answer"]) != previous:
                    raise ValueError("conversation_changed")
                pending = turns[offset:] if reuse else turns
                message = render(pending)
                if prefs["structured"]:
                    message += "\n\n" + FORMAT
                for attempt in range(2):
                    before = await exchange(run,tab,context,url,system,before,message,output,prefs)
                    raw = before["answer"]
                    answer = decode(raw) if prefs["structured"] else raw
                    if answer:
                        await output.write(answer,final=True)
                        if prefs["memory"] and len(browser.conversations) < 12:
                            remember(browser,target,url,scope,turns+[("assistant",answer)],raw)
                        return answer
                    if attempt or not prefs["repair"]:
                        raise ValueError("invalid_model_json")
                    message = CORRECT
