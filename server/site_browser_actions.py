"""Run three fixed DOM operations on a single configured browser tab."""
import asyncio
import json
import secrets
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from websockets.exceptions import ConnectionClosed

ANSWER_STABLE_SECONDS = 1.8
KINDS = ("input-box", "send-button", "answer-box")
COMMAND = r"""({url, kind, selector, message, check, requireEmpty}) => {
  if (location.origin !== new URL(url).origin) return {error: "wrong_tab"};
  let matches;
  try { matches = document.querySelectorAll(selector); }
  catch { return {error: "invalid_selector"}; }
  if (matches.length !== 1) return {error: matches.length ? "ambiguous_selector" : "element_missing"};
  const element = matches[0];
  const visible = element instanceof HTMLElement && element.checkVisibility({
    checkVisibilityCSS: true, checkOpacity: true
  });
  if (!visible || element.closest("[inert]")) return {error: "element_unavailable"};
  if (kind === "input-box") {
    const field = element instanceof HTMLTextAreaElement ||
      (element instanceof HTMLInputElement && ["text", "search"].includes(element.type));
    const editable = element.isContentEditable && !element.parentElement?.isContentEditable;
    if ((!field && !editable) || element.matches(":disabled, [readonly], [aria-disabled=true]")) {
      return {error: "element_unavailable"};
    }
    if (check) return {ok: true};
    if (requireEmpty && (field ? element.value : element.innerText).trim()) return {error: "input_not_empty"};
    element.focus();
    if (field) {
      const fieldType = element instanceof HTMLTextAreaElement ? HTMLTextAreaElement : HTMLInputElement;
      Object.getOwnPropertyDescriptor(fieldType.prototype, "value").set.call(element, message);
      element.dispatchEvent(new Event("input", {bubbles: true}));
    } else {
      const original = element.innerText;
      const matchesMessage = () => element.isConnected && element.innerText.trim() === message.trim();
      // A modal can retain focus. Never direct a document command into its editor.
      if (document.activeElement === element) {
        const range = document.createRange();
        range.selectNodeContents(element);
        const selection = getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        if (document.activeElement === element && element.contains(selection.anchorNode)) {
          document.execCommand("insertText", false, message);
        }
      }
      if (matchesMessage()) return {ok: true};
      if (!element.isConnected || original.trim() || element.innerText !== original) return {error: "input_failed"};

      // Rich editors such as ProseMirror handle paste through their own document model.
      const data = new DataTransfer();
      data.setData("text/plain", message);
      element.dispatchEvent(new ClipboardEvent("paste", {clipboardData: data, bubbles: true, cancelable: true}));
      if (!matchesMessage()) return {error: "input_failed"};
    }
    return {ok: true};
  }
  if (kind === "send-button") {
    if (!element.matches('button, input[type=submit], [role=button]') ||
        (!check && element.matches(":disabled, [aria-disabled=true]"))) return {error: "element_unavailable"};
    if (!check) element.click();
    return {ok: true};
  }
  if (element.matches("input,textarea,select") || element.isContentEditable) return {error: "element_unavailable"};
  return check ? {ok: true} : {ok: true, answer: element.innerText.slice(0, 32000)};
}"""


def validate_selector(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 500:
        raise ValueError("invalid_selector")
    return value.strip()


async def command(socket, method, params=None, session=None):
    request = {"id": secrets.randbelow(2**30) + 1, "method": method, "params": params or {}}
    if session:
        request["sessionId"] = session
    await socket.send(json.dumps(request))
    while True:
        response = json.loads(await socket.recv())
        if isinstance(response, dict) and response.get("id") == request["id"]:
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


async def find_target(browser, url, open_missing):
    socket = browser.socket
    targets = (await command(socket, "Target.getTargets"))["targetInfos"]
    remembered = browser.action_tabs.get(url)
    previous = next((target for target in targets if target["targetId"] == remembered
                     and target["type"] == "page"), None)
    if previous:
        if web_origin(previous["url"]) == web_origin(url):
            return remembered
        if not open_missing:
            raise ValueError("wrong_tab")
    browser.action_tabs.pop(url, None)
    matches = [t for t in targets if t["type"] == "page" and t["url"].split("#", 1)[0] == url]
    if len(matches) > 1:
        raise ValueError("multiple_tabs")
    if matches:
        return matches[0]["targetId"]
    if not open_missing:
        raise ValueError("tab_missing")
    return (await command(socket, "Target.createTarget", {"url": url}))["targetId"]


@asynccontextmanager
async def configured_tab(browser, url, *, open_missing=False):
    socket = browser.socket
    url = url.split("#", 1)[0]
    session = None
    if browser.operator_lock.locked():
        raise ValueError("browser_busy")
    async with browser.operator_lock:
        try:
            async with asyncio.timeout(5):
                target = await find_target(browser, url, open_missing)
                if open_missing:
                    await command(socket, "Target.activateTarget", {"targetId": target})
                session = (await command(socket, "Target.attachToTarget", {
                    "targetId": target, "flatten": True,
                }))["sessionId"]
                browser.action_tabs[url] = target
            yield socket, session
        except (ConnectionClosed, TimeoutError, KeyError, TypeError, json.JSONDecodeError):
            raise ValueError("browser_unavailable") from None
        finally:
            if session:
                try:
                    async with asyncio.timeout(1):
                        await command(socket, "Target.detachFromTarget", {"sessionId": session})
                except (ConnectionClosed, TimeoutError, ValueError, KeyError):
                    pass


async def evaluate(tab, fields):
    socket, session = tab
    expression = "(" + COMMAND + ")(" + json.dumps(fields) + ")"
    async with asyncio.timeout(3):
        reply = await command(socket, "Runtime.evaluate", {
            "expression": expression, "returnByValue": True, "timeout": 1000,
        }, session)
    result = reply.get("result", {}).get("value")
    if not isinstance(result, dict):
        raise ValueError("browser_command_failed")
    if "error" in result:
        code = result["error"]
        if code in ("wrong_tab", "invalid_selector", "ambiguous_selector",
                    "element_missing", "element_unavailable", "input_failed", "input_not_empty"):
            raise ValueError(code)
        raise ValueError("browser_command_failed")
    if result.get("ok") is not True:
        raise ValueError("browser_command_failed")
    answer = result.get("answer")
    return {"ok": True, **({"answer": answer[:32000]} if
            fields["kind"] == "answer-box" and isinstance(answer, str) else {})}


async def run_on_tab(browser, fields):
    async with configured_tab(browser, fields["url"]) as tab:
        return await evaluate(tab, fields)


async def verify_chat(browser, url, selectors):
    async with configured_tab(browser, url) as tab:
        async def run(kind, **fields):
            return await evaluate(tab, {"url": url, "kind": kind, "selector": selectors[kind], **fields})

        for kind in KINDS:
            await run(kind, check=True)
        baseline = (await run("answer-box")).get("answer", "").strip()
        number = str(100000 + secrets.randbelow(900000))
        if number == baseline:
            number = str(100000 + (int(number) - 99999) % 900000)
        await run("input-box", requireEmpty=True, message="Reply with exactly this number and nothing else: " + number)
        loop = asyncio.get_running_loop()
        ready_until = loop.time() + 3
        while True:
            try:
                await run("send-button")
                break
            except ValueError as error:
                if str(error) not in ("element_unavailable", "element_missing") or loop.time() >= ready_until:
                    raise
                await asyncio.sleep(.25)
        ends = loop.time() + 28
        matched_at = None
        while loop.time() < ends:
            try:
                answer = (await run("answer-box")).get("answer", "").strip()
                if answer == number:
                    matched_at = loop.time() if matched_at is None else matched_at
                    if loop.time() - matched_at >= ANSWER_STABLE_SECONDS:
                        return
                else:
                    matched_at = None
            except ValueError as error:
                if str(error) not in ("element_missing", "element_unavailable"):
                    raise
                matched_at = None
            await asyncio.sleep(.6)
        raise ValueError("answer_not_verified")
