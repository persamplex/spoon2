"""Resolve browser targets, serialize access and retire only Spoon2-created tabs."""
import asyncio
import json
import secrets
from contextlib import asynccontextmanager, suppress
from time import monotonic
from urllib.parse import urlsplit

from websockets.exceptions import ConnectionClosed

from api.parallel import Channel

IDLE_SECONDS = 15 * 60


async def command(socket, method, params=None, session=None):
    request = {"id": secrets.randbelow(2**30) + 1, "method": method, "params": params or {}}
    if session:
        request["sessionId"] = session
    if isinstance(socket, Channel):
        response = await socket.request(request)
    else:
        await socket.send(json.dumps(request))
        while True:
            response = json.loads(await socket.recv())
            if isinstance(response, dict) and response.get("id") == request["id"]:
                break
    if "error" in response:
        raise ValueError("browser_command_failed")
    return response["result"]


def web_origin(url):
    try:
        parts = urlsplit(url)
        default_port = {"http": 80, "https": 443}.get(parts.scheme)
        if default_port and parts.hostname:
            return parts.scheme, parts.hostname, parts.port or default_port
    except ValueError:
        pass
    return None


async def pages(browser, *, channel=None):
    result = await command(channel or browser.socket, "Target.getTargets")
    return {t["targetId"]: t for t in result["targetInfos"] if t["type"] == "page"}


def restore_tabs(browser, registry):
    browser.registry = registry
    browser.action_tabs = registry.managed_tabs(browser.device.id)
    browser.owned_tabs = dict.fromkeys(browser.action_tabs.values(), monotonic() + IDLE_SECONDS)
    for key,target in browser.action_tabs.items():
        if key.endswith("#spoon2-api-"+target):
            # Conversation fingerprints do not survive a reconnect. The page
            # still needs the API expiry guard, including its visibility age.
            browser.api_used[target] = (key.split("#")[0], float("-inf"))
            browser.owned_tabs[target] = float("inf")
        elif key.endswith("#spoon2-idle-"+target):
            browser.idle_pages[target] = key.split("#")[0]
            browser.owned_tabs[target] = float("inf")


def forget(browser, target):
    if target in browser.owned_tabs and browser.registry:
        browser.registry.track_tab(browser.device.id, target)
    browser.owned_tabs.pop(target, None)
    getattr(browser,"idle_pages",{}).pop(target,None)
    getattr(browser,"api_used",{}).pop(target,None)
    getattr(browser,"conversations",{}).pop(target,None)
    browser.recovery_until.pop(target, None)
    browser.pending_replies.pop(target, None)
    browser.action_tabs = {url: tab for url, tab in browser.action_tabs.items() if tab != target}


async def find_target(browser, url, open_missing):
    tabs = await pages(browser)
    target = browser.action_tabs.get(url)
    if target in tabs:
        if web_origin(tabs[target]["url"]) == web_origin(url):
            return target
        forget(browser, target)
        if not open_missing:
            raise ValueError("wrong_tab")
    elif target:
        forget(browser, target)
    matches = [key for key, tab in tabs.items() if key not in browser.conversations and key not in browser.idle_pages and key not in browser.api_used and tab["url"].split("#", 1)[0] == url]
    if len(matches) > 1:
        raise ValueError("multiple_tabs")
    if matches:
        return matches[0]
    if not open_missing:
        raise ValueError("tab_missing")
    target = (await command(browser.socket, "Target.createTarget", {"url": url}))["targetId"]
    browser.owned_tabs[target] = monotonic() + IDLE_SECONDS
    if browser.registry:
        browser.registry.track_tab(browser.device.id, target, url)
    return target


@asynccontextmanager
async def selected_target(browser, url, open_missing):
    if browser.operator_lock.locked():
        raise ValueError("browser_busy")
    url = url.split("#", 1)[0]
    async with browser.operator_lock:
        try:
            async with asyncio.timeout(5):
                target = await find_target(browser, url, open_missing)
                browser.action_tabs[url] = target
                if open_missing:
                    await command(browser.socket, "Target.activateTarget", {"targetId": target})
            try:
                yield target
            finally:
                if target in browser.owned_tabs:
                    browser.owned_tabs[target] = monotonic() + IDLE_SECONDS
        except (ConnectionClosed, TimeoutError, KeyError, TypeError, json.JSONDecodeError):
            raise ValueError("browser_unavailable") from None


@asynccontextmanager
async def attached(socket, target):
    async with asyncio.timeout(3):
        session = (await command(socket, "Target.attachToTarget", {
            "targetId": target, "flatten": True,
        }))["sessionId"]
    try:
        yield socket, session
    finally:
        with suppress(ConnectionClosed, TimeoutError, ValueError, KeyError):
            async with asyncio.timeout(1):
                await command(socket, "Target.detachFromTarget", {"sessionId": session})


@asynccontextmanager
async def configured_tab(browser, url, *, open_missing=False):
    async with selected_target(browser, url, open_missing) as target, attached(browser.socket, target) as tab:
        yield tab


# Missing visibility history is not proof of inactivity. Return only a boolean.
IDLE_CHECK = """({url, ms, apiChat=false}) => {
  const last = performance.getEntriesByType('visibility-state').at(-1);
  if (location.href !== url || !document.hidden || document.hasFocus() ||
      last?.name !== 'hidden' || performance.now() - last.startTime < ms ||
      document.readyState !== 'complete' || document.pictureInPictureElement ||
      document.querySelector('[aria-busy=true],[data-streaming=true],[data-testid=composer-stop]')) return false;
  const project = apiChat && location.hostname === 'chats-ai.fastpass-panel.ir';
  if (project && document.querySelector('[data-talvt-turn-state]:not([data-talvt-turn-state=complete]),' +
      'form button[data-testid=stop-button],form button[aria-label^="Stop" i]')) return false;
  // Completed Fastpass replies retain a hidden renderer sandbox indefinitely.
  for (const frame of document.querySelectorAll('iframe')) {
    if (!project || !frame.hidden || frame.title !== 'DIL execution sandbox' ||
        frame.sandbox.value !== 'allow-scripts' || frame.offsetHeight || frame.offsetWidth ||
        !document.querySelector('[data-talvt-turn-state=complete] [data-response-body]')) return false;
  }
  // EcoGPT automatically opens a sign-in prompt in background chats. Only
  // exempt its empty email form. All field and media checks still apply.
  for (const modal of document.querySelectorAll('dialog[open],[aria-modal=true]')) {
    if (!apiChat || location.hostname !== 'ecogpt.com' || !modal.matches('dialog[open][aria-modal=true]') ||
        modal.querySelectorAll('input').length !== 1 || !modal.querySelector('form input[type=email]') ||
        modal.querySelector('textarea,[contenteditable=true],select')) return false;
  }
  if (location.hostname === 'gapgpt.ir' &&
      [...document.querySelectorAll('.composer-trailing button')].some(button =>
        button.querySelector('i')?.textContent.trim() === 'stop' ||
        /توقف پاسخ|stop (generating|response)/i.test(button.getAttribute('aria-label') || ''))) return false;
  const busy = el => {
    // GapGPT's read-only Quasar dropdowns mirror their selected option.
    if (location.hostname === 'gapgpt.ir' && el.matches('input.q-select__focus-target[readonly]') &&
        el.value === el.defaultValue) return false;
    return el.matches('audio,video') ? !el.paused :
      el.isContentEditable ? el.textContent.trim() || el.querySelector('img,video') : el.value;
  };
  return ![...document.querySelectorAll('audio,video,textarea,[contenteditable]:not([contenteditable=false]),' +
    'input:not([type=hidden],[type=button],[type=submit],[type=checkbox],[type=radio],[type=range],[type=color])')].some(busy);
}"""


async def retire_idle_tab(browser):
    # Limit work to one due target per heartbeat and yield to foreground actions.
    due = next((tab for tab, at in browser.owned_tabs.items() if at <= monotonic()), None)
    if not due or browser.operator_lock.locked():
        return
    browser.owned_tabs.pop(due)
    browser.owned_tabs[due] = monotonic() + 60
    with suppress(ConnectionClosed, TimeoutError, ValueError, KeyError, TypeError):
        async with browser.operator_lock, asyncio.timeout(3):
            tabs = await pages(browser)
            tab = tabs.get(due)
            saved = next((url for url, key in browser.action_tabs.items() if key == due), None)
            if not tab or not saved or web_origin(tab["url"]) != web_origin(saved):
                forget(browser, due)
                return
            if len(tabs) < 2 or tab.get("attached"):
                return
            args = json.dumps({"url": tab["url"], "ms": IDLE_SECONDS * 1000})
            async with attached(browser.socket, due) as (socket, session):
                reply = await command(socket, "Runtime.evaluate", {
                    "expression": f"({IDLE_CHECK})({args})", "returnByValue": True, "timeout": 500,
                }, session)
                if reply["result"].get("value") is True:
                    if (await command(socket, "Target.closeTarget", {"targetId": due})).get("success"):
                        forget(browser, due)
