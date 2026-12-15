"""Keep only exact conversation fingerprints on the connected browser."""
from contextlib import asynccontextmanager, suppress
import asyncio
import json
from time import monotonic

from websockets.exceptions import ConnectionClosed

from api.keys import digest
from api.page_pool import FASTPASS, track
from browser_tabs import IDLE_SECONDS, attached, command, forget, pages, web_origin


def signature(value):
    return digest(json.dumps(value,ensure_ascii=False,sort_keys=True))


def continuation(browser, scope, turns, prefs):
    for target, (owner, length, prefix, previous) in list(browser.conversations.items()):
        used = browser.api_used.get(target)
        # Keep Alive controls guarded retirement. A protected, still-open
        # target can resume only after the runner verifies its last answer.
        if not used:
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
    defer_close = False
    fresh = not target or browser.action_tabs.get(url.split("#",1)[0]+"#spoon2-idle-"+target) == target
    if not target:
        created = await command(socket, "Target.createTarget", {"url": url, "background": True})
        target = created["targetId"]
    # Persist ownership before navigation / streaming can be interrupted.
    track(browser,target,url,"api")
    try:
        async with attached(socket, target) as tab:
            yield target, tab
    except (TimeoutError, asyncio.CancelledError):
        defer_close = True
        raise
    except ValueError as exc:
        if str(exc) == "input_not_empty":
            # Never close a reserved editor if a draft appeared after the check.
            if fresh and web_origin(url)[1] == FASTPASS:
                track(browser,target,url,"idle")
                browser.idle_pages[target] = url
            else:
                forget(browser,target)
        if str(exc) in ("no_reply","answer_incomplete","browser_busy","conversation_changed"):
            # A late answer may still arrive. Let guarded maintenance decide.
            defer_close = True
        raise
    finally:
        unclaimed = (target not in browser.conversations and target not in browser.idle_pages
                     and target in browser.owned_tabs)
        if unclaimed:
            browser.api_used[target] = (url, monotonic() if defer_close else float("-inf"))
        if unclaimed and not defer_close:
            with suppress(TimeoutError, ConnectionClosed, ValueError, KeyError):
                async with asyncio.timeout(3):
                    current = (await pages(browser,channel=socket)).get(target)
                    if current and web_origin(current["url"]) == web_origin(url):
                        closed = await command(socket, "Target.closeTarget", {"targetId":target})
                        if closed.get("success"):
                            forget(browser,target)
                    else:
                        forget(browser,target)
