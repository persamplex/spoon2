"""Preload verified sites and expire background API chats on each enrolled bridge."""
import asyncio
import json
import sqlite3
from collections import Counter
from contextlib import closing, suppress
from time import monotonic

from websockets.exceptions import ConnectionClosed

from api.catalog import options
from api.keys import digest
from browser_tabs import IDLE_CHECK, attached, command, forget, pages, web_origin
from site_browser_actions import challenge_message
from trace_log import trace


# A preloaded target must still be a clean start page, not a chat or a user draft.
CLEAN = r"""async ({url, selector, recoverProbe=false, completed=[]}) => {
  const expected = new URL(url);
  if (location.origin !== expected.origin || location.pathname !== expected.pathname ||
      location.search !== expected.search || location.hash !== expected.hash) return 'navigated';
  const boxes = [...document.querySelectorAll(selector)].filter(el =>
    !el.closest('[inert],[hidden],[aria-hidden=true]') &&
    el.checkVisibility({checkVisibilityCSS:true, checkOpacity:true}));
  if (document.readyState === 'loading' || !boxes.length) return 'loading';
  if (boxes.length !== 1) return 'ambiguous';
  const box = boxes[0];
  if (box.matches(':disabled,[readonly],[aria-disabled=true]')) return 'loading';
  const turns = '[data-role=assistant],[data-message-author-role=assistant],.ds-markdown,.markdown-container,[data-streaming=true],[data-chatgpt-assistant-response],[data-accepted-prompt-id]';
  if (document.querySelector(turns))
    return 'conversation';
  if (box.querySelector('img,video,audio,[contenteditable=false],[data-composer-pasted-text]') ||
      [...document.querySelectorAll('input[type=file]')].some(el => el.files.length)) return 'draft';
  const text = (box.value ?? box.innerText ?? '').trim();
  if (!text) return 'ready';
  // Fastpass can mirror a completed first turn into the next project tab.
  // Never send its text to the server or clear a changed/visible editor.
  const prefix = __PROBE_PREFIX__;
  const number = text.slice(-6);
  const probe = /^[1-9]\d{5}$/.test(number) && text === prefix + '\n\n' + number;
  const intact = () => document.hidden && box.isConnected && box.innerText.trim() === text &&
    location.href === expected.href && !document.querySelector(turns) &&
    ![...document.querySelectorAll('input[type=file]')].some(el => el.files.length) &&
    box.textContent === text.replace(/\n/g,'') &&
    !box.querySelector(':not(p,br,span[data-prompt-literal-paste]),[contenteditable=false]');
  if (!recoverProbe || location.hostname !== 'chats-ai.fastpass-panel.ir' ||
      document.hasFocus() || !box.isContentEditable ||
      !box.matches('form [data-composer-input] .ProseMirror') || !intact()) return 'draft';
  if (!probe) {
    const history = performance.getEntriesByType('visibility-state');
    if (!completed.length || !crypto.subtle || !history.length || history.some(e => e.name !== 'hidden') ||
        document.querySelector('dialog[open],[aria-modal=true]'))
      return 'draft';
    const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
    const hash = Array.from(new Uint8Array(bytes), x => x.toString(16).padStart(2,'0')).join('');
    if (!completed.includes(hash) || document.hasFocus() || !intact()) return 'draft';
  }
  box.focus({preventScroll:true});
  if (document.activeElement !== box || !intact()) return 'draft';
  getSelection().selectAllChildren(box);
  if (!document.execCommand('delete', false)) return 'draft';
  return probe ? 'probe_cleared' : 'echo_cleared';
}""".replace("__PROBE_PREFIX__", json.dumps(challenge_message("").rstrip()))


def remember_input(browser, url, message):
    """Keep only recent completed project inputs on this connection."""
    now = monotonic()
    recent = [(stamp, value) for stamp, value in browser.completed_inputs.get(url, ())
              if now - stamp < 900]
    browser.completed_inputs[url] = [*recent[-3:], (now, digest(message.replace("\r\n","\n").strip()))]


def track(browser, target, url, kind):
    key = url.split("#",1)[0] + "#spoon2-" + kind + "-" + target
    if browser.registry:
        browser.registry.track_tab(browser.device.id,target,key)
    for old, existing in list(browser.action_tabs.items()):
        if existing == target and old != key:
            del browser.action_tabs[old]
    browser.action_tabs[key] = target
    # The general panel heartbeat must never retire a reserved or in-flight tab.
    browser.owned_tabs[target] = float("inf")


async def page_value(channel, target, script, **fields):
    async with attached(channel,target) as (socket,session):
        reply = await command(socket,"Runtime.evaluate",{
            "expression":f"({script})({json.dumps(fields)})", "returnByValue":True,
            "awaitPromise":True, "timeout":500,
        },session)
    return reply.get("result",{}).get("value")


async def test_page(channel, target, script, **fields):
    return await page_value(channel, target, script, **fields) is True


async def claim_idle(browser, channel, url, selector, diagnostics=None):
    diag = diagnostics if diagnostics is not None else {}
    diag["idle_result"] = "empty"
    for target, site in list(browser.idle_pages.items()):
        # Reserve synchronously before any CDP round trip.
        if site != url or browser.idle_pages.pop(target,None) != url:
            continue
        claimed = False
        state = "unavailable"
        try:
            async with asyncio.timeout(3):
                info = (await pages(browser,channel=channel)).get(target)
                if not info or web_origin(info["url"]) != web_origin(url):
                    state = "gone"
                    forget(browser,target)
                    continue
                if info.get("attached"):
                    state = "attached"
                    continue
                completed = [value for stamp, value in browser.completed_inputs.get(url, ())
                             if monotonic() - stamp < 900]
                for _ in range(6):
                    state = await page_value(channel,target,CLEAN,url=url,selector=selector,
                                             completed=completed,
                                             recoverProbe=not (diag.get("probe_cleanup") or diag.get("echo_cleanup")))
                    if state in ("probe_cleared","echo_cleared"):
                        # Re-read after the framework has settled. Never delete twice.
                        diag["echo_cleanup" if state == "echo_cleared" else "probe_cleanup"] = True
                        state = "loading"
                    if state != "loading":
                        break
                    await asyncio.sleep(.15)
                if state == "ready":
                    claimed = True
                    return target
                if state in ("navigated","conversation"):
                    # Relinquish a page taken over by a user, including on reconnect.
                    forget(browser,target)
                    continue
        except (ValueError, KeyError, TimeoutError) as exc:
            state = type(exc).__name__
        finally:
            diag["idle_result"] = state if state in ("ready","gone","attached","loading","ambiguous",
                "navigated","conversation","draft","TimeoutError","ValueError","KeyError") else "unavailable"
            if not claimed and target in browser.owned_tabs:
                browser.idle_pages[target] = site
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


async def maintain(browser, prefs, sites, *, audit=False, retire=True):
    """The maintenance pass runs with exclusive CDP access between user operations."""
    now = monotonic()
    wanted = prefs["idle_count"] if prefs["idle_page"] else 0
    counts = Counter(browser.idle_pages.values())
    due = {}
    for target, url in browser.idle_pages.items():
        if url not in sites or counts[url] > wanted:
            due[target] = (url,0)
            counts[url] -= 1
    # Only the newest completed chat per site stays warm. In-flight tabs
    # are absent from api_used and protected by the operator lock.
    warm = set()
    for target,(url,used) in sorted(browser.api_used.items(), key=lambda row: -row[1][1]):
        if used == float("-inf"):
            due[target] = (url, prefs["keep_seconds"] if prefs["keep_alive"] else 120)
        elif not prefs["memory"] or url not in sites:
            due[target] = (url,0)
        elif prefs["keep_alive"] and now-used >= prefs["keep_seconds"]:
            due[target] = (url,prefs["keep_seconds"])
        elif url in warm:
            due[target] = (url,0)
        else:
            warm.add(url)
    # Completed conversations cannot serve as clean start pages.
    missing = any(counts[url] < wanted for url in sites)
    if not retire:
        due.clear()
    if browser.operator_lock.locked():
        # Wait until requests finish before deciding whether a spare is needed.
        return
    if not due and not missing and not (audit and (browser.api_used or browser.idle_pages)):
        return
    async with browser.operator_lock, asyncio.timeout(4):
        tabs = await pages(browser)
        budget = 3
        for target in list(browser.idle_pages) + list(browser.api_used):
            url = browser.idle_pages.get(target) or browser.api_used[target][0]
            info = tabs.get(target)
            if not info or web_origin(info["url"]) != web_origin(url):
                forget(browser,target)
                continue
            if target not in due or info.get("attached") or len(tabs) < 2:
                continue
            if not budget:
                break
            budget -= 1
            # Rotate protected targets so one draft cannot starve the queue.
            pool = browser.api_used if target in browser.api_used else browser.idle_pages
            pool[target] = pool.pop(target)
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
        if missing:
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
            # Protected chats (e.g. active media) may stay open past the timer.
            # Do not keep taking the exclusive connection every second for them.
            await maintain(browser,prefs,sites,audit=audit,retire=audit)
            if audit:
                audit_at = monotonic()+15
        except ConnectionClosed:
            return
        except (TimeoutError,ValueError,KeyError,TypeError,sqlite3.Error) as exc:
            trace("api.page",browser.device.id,action="maintenance_failed",reason=type(exc).__name__)
            await asyncio.sleep(4)
        await asyncio.sleep(1)
