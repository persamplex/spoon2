"""Keep only exact conversation fingerprints on the connected browser."""
from contextlib import asynccontextmanager, suppress
import asyncio
import json
from time import monotonic

from websockets.exceptions import ConnectionClosed

from api.keys import digest
from api.page_pool import track
from browser_tabs import IDLE_SECONDS, attached, command, forget, pages, web_origin


def signature(value):
    return digest(json.dumps(value,ensure_ascii=False,sort_keys=True))


def continuation(browser, scope, turns, prefs):
    for target, (owner, length, prefix, previous) in list(browser.conversations.items()):
        used = browser.api_used.get(target)
        if not used or (prefs["keep_alive"] and monotonic()-used[1] >= prefs["keep_seconds"]):
            browser.conversations.pop(target)
        elif owner == scope and len(turns) > length and signature(turns[:length]) == prefix:
            browser.conversations.pop(target)
            browser.api_used.pop(target)
            browser.owned_tabs[target] = monotonic()+IDLE_SECONDS
            return target, length, previous
    return None, 0, None


def remember(browser, target, url, scope, turns, raw):
    browser.api_used[target] = (url,monotonic())
    browser.conversations[target] = (scope,len(turns),signature(turns),digest(raw))


@asynccontextmanager
async def request_tab(browser, url, target, socket):
    if not target:
        created = await command(socket, "Target.createTarget", {"url": url, "background": True})
        target = created["targetId"]
    # Persist ownership before navigation / streaming can be interrupted.
    track(browser,target,url,"api")
    try:
        async with attached(socket, target) as tab:
            yield target, tab
    except ValueError as exc:
        if str(exc) == "input_not_empty":
            # Never close a reserved editor if a draft appeared after the check.
            forget(browser,target)
        raise
    finally:
        if target not in browser.conversations and target in browser.owned_tabs:
            browser.api_used[target] = (url, float("-inf"))
            with suppress(TimeoutError, ConnectionClosed, ValueError, KeyError):
                async with asyncio.timeout(3):
                    current = (await pages(browser,channel=socket)).get(target)
                    if current and web_origin(current["url"]) == web_origin(url):
                        closed = await command(socket, "Target.closeTarget", {"targetId":target})
                        if closed.get("success"):
                            forget(browser,target)
                    else:
                        forget(browser,target)
