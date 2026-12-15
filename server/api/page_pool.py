"""Preload verified sites and expire background API chats on each enrolled bridge."""
import asyncio
import json
import sqlite3
from collections import Counter
from contextlib import closing, suppress
from time import monotonic

from websockets.exceptions import ConnectionClosed

from api.catalog import options
from browser_tabs import IDLE_CHECK, IDLE_SECONDS, attached, command, forget, pages, web_origin
from trace_log import trace


# A preloaded target must still be a clean start page, not a chat or a user draft.
CLEAN = """({url, selector}) => {
  const box = document.querySelector(selector);
  return location.href === new URL(url).href && document.hidden && !document.hasFocus() &&
    document.readyState !== 'loading' && !!box && !document.querySelector('[data-role=assistant]') &&
    !(box.value ?? box.innerText ?? '').trim() &&
    !box.querySelector('img,video,audio,[contenteditable=false]');
}"""


def track(browser, target, url, kind):
    key = url.split("#",1)[0] + "#spoon2-" + kind + "-" + target
    if browser.registry:
        browser.registry.track_tab(browser.device.id,target,key)
    browser.action_tabs[key] = target
    # The general panel heartbeat must never retire a reserved or in-flight tab.
    browser.owned_tabs[target] = float("inf")


async def test_page(channel, target, script, **fields):
    async with attached(channel,target) as (socket,session):
        reply = await command(socket,"Runtime.evaluate",{
            "expression":f"({script})({json.dumps(fields)})", "returnByValue":True, "timeout":500,
        },session)
    return reply.get("result",{}).get("value") is True


async def claim_idle(browser, channel, url, selector):
    for target, site in list(browser.idle_pages.items()):
        if site != url or browser.idle_pages.pop(target,None) != url:
            continue
        try:
            async with asyncio.timeout(2):
                info = (await pages(browser,channel=channel)).get(target)
                if info and not info.get("attached") and web_origin(info["url"]) == web_origin(url):
                    if await test_page(channel,target,CLEAN,url=url,selector=selector):
                        return target
        except (ValueError, KeyError, TimeoutError):
            pass
        # A person may have taken over this target. Never clear or close their tab.
        # Leave it to the guarded panel cleanup if it is still loading.
        browser.owned_tabs[target] = monotonic()+IDLE_SECONDS
    return None


async def preload(browser, channel, sites, wanted):
    # Create one page per pass and reserve the target before the next request.
    counts = Counter(browser.idle_pages.values())
    for url in sites:
        if counts[url] < wanted:
            target = (await command(channel,"Target.createTarget",{"url":url,"background":True}))["targetId"]
            track(browser,target,url,"idle")
            browser.idle_pages[target] = url
            trace("api.page",browser.device.id,action="preloaded",ready_count=len(browser.idle_pages))
            break


async def maintain(browser, prefs, sites, *, audit=False):
    """The maintenance pass runs with exclusive CDP access between user operations."""
    now = monotonic()
    wanted = prefs["idle_count"] if prefs["idle_page"] else 0
    counts = Counter(browser.idle_pages.values())
    due = {}
    for target, url in browser.idle_pages.items():
        if url not in sites or counts[url] > wanted:
            due[target] = (url,0)
            counts[url] -= 1
    for target,(url,used) in browser.api_used.items():
        if not prefs["memory"] or url not in sites:
            due[target] = (url,0)
        elif prefs["keep_alive"] and now-used >= prefs["keep_seconds"]:
            due[target] = (url,prefs["keep_seconds"])
    missing = any(counts[url] < wanted for url in sites)
    if browser.operator_lock.locked():
        # Refill while a reply is streaming, using the existing CDP reader.
        if missing and browser.api_pool.active and not browser.api_pool.slots.locked():
            async with asyncio.timeout(4), browser.api_pool.acquire(browser) as channel:
                await preload(browser,channel,sites,wanted)
        return
    if not due and not missing and not (audit and (browser.api_used or browser.idle_pages)):
        return
    async with browser.operator_lock, asyncio.timeout(4):
        tabs = await pages(browser)
        for target in list(browser.idle_pages) + list(browser.api_used):
            url = browser.idle_pages.get(target) or browser.api_used[target][0]
            info = tabs.get(target)
            if not info or web_origin(info["url"]) != web_origin(url):
                forget(browser,target)
                continue
            if target not in due or info.get("attached") or len(tabs) < 2:
                continue
            _,seconds = due[target]
            # A user can close a page between listing and attaching.
            with suppress(ValueError,KeyError):
                if await test_page(browser.socket,target,IDLE_CHECK,url=info["url"],ms=seconds*1000,
                                   apiChat=target in browser.api_used):
                    closed = await command(browser.socket,"Target.closeTarget",{"targetId":target})
                    if closed.get("success"):
                        forget(browser,target)
                        tabs.pop(target)
                        trace("api.page",browser.device.id,action="retired",idle_seconds=seconds)
        await preload(browser,browser.socket,sites,wanted)


async def supervise(browser):
    audit_at = 0
    while True:
        try:
            with closing(browser.registry.connect()) as db:
                prefs = options(db)
                sites = [row[0] for row in db.execute(
                    "SELECT url FROM verified_site_actions WHERE device_id=?", (browser.device.id,))]
            audit = monotonic() >= audit_at
            await maintain(browser,prefs,sites,audit=audit)
            if audit:
                audit_at = monotonic()+15
        except ConnectionClosed:
            return
        except (TimeoutError,ValueError,KeyError,TypeError,sqlite3.Error) as exc:
            trace("api.page",browser.device.id,action="maintenance_failed",reason=type(exc).__name__)
            await asyncio.sleep(4)
        await asyncio.sleep(1)
