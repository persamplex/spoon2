"""Keep only exact conversation fingerprints on the connected browser."""
from contextlib import asynccontextmanager, suppress
import asyncio
import json
from time import monotonic

from websockets.exceptions import ConnectionClosed

from api_catalog import digest
from browser_tabs import IDLE_SECONDS, attached, command, forget, pages, web_origin


def signature(value):
    return digest(json.dumps(value,ensure_ascii=False,sort_keys=True))


def continuation(browser, scope, turns):
    for target, (owner, length, prefix, previous) in list(browser.conversations.items()):
        if browser.owned_tabs.get(target,0) <= monotonic():
            browser.conversations.pop(target)
        elif owner == scope and len(turns) > length and signature(turns[:length]) == prefix:
            return target, length, previous
    return None, 0, None


def remember(browser, target, url, scope, turns, raw):
    browser.conversations[target] = (scope,len(turns),signature(turns),digest(raw))
    browser.owned_tabs[target] = monotonic() + IDLE_SECONDS
    key = url.split("#")[0] + "#spoon2-api-" + target
    browser.action_tabs[key] = target
    if browser.registry:
        browser.registry.track_tab(browser.device.id,target,key)


@asynccontextmanager
async def request_tab(browser, url, target):
    socket = browser.socket
    if not target:
        created = await command(socket, "Target.createTarget", {"url": url, "background": True})
        target = created["targetId"]
    else:
        browser.conversations.pop(target,None)
    try:
        async with attached(socket, target) as tab:
            yield target, tab
    finally:
        if target not in browser.conversations:
            with suppress(TimeoutError, ConnectionClosed, ValueError, KeyError):
                async with asyncio.timeout(3):
                    current = (await pages(browser)).get(target)
                    if current and web_origin(current["url"]) == web_origin(url):
                        await command(socket, "Target.closeTarget", {"targetId":target})
                    forget(browser,target)
