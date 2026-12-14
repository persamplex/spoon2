"""Run three fixed DOM operations on a single configured browser tab."""
import asyncio
import json
import secrets

from websockets.exceptions import ConnectionClosed

KINDS = ("input-box", "send-button", "answer-box")
COMMAND = r"""({url, kind, selector, message, check}) => {
  const page = new URL(location.href);
  page.hash = "";
  const expected = new URL(url);
  expected.hash = "";
  if (page.href !== expected.href) return {error: "wrong_tab"};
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
    element.focus();
    if (field) {
      const fieldType = element instanceof HTMLTextAreaElement ? HTMLTextAreaElement : HTMLInputElement;
      Object.getOwnPropertyDescriptor(fieldType.prototype, "value").set.call(element, message);
      element.dispatchEvent(new Event("input", {bubbles: true}));
    } else {
      const range = document.createRange();
      range.selectNodeContents(element);
      const selection = getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      if (!document.execCommand("insertText", false, message)) return {error: "input_failed"};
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


async def run_on_tab(browser, fields):
    socket = browser.socket
    url = fields["url"].split("#", 1)[0]
    session = None
    async with browser.operator_lock:
        try:
            async with asyncio.timeout(5):
                targets = (await command(socket, "Target.getTargets"))["targetInfos"]
                matches = [t for t in targets if t["type"] == "page" and t["url"].split("#", 1)[0] == url]
                if len(matches) != 1:
                    raise ValueError("multiple_tabs" if matches else "tab_missing")
                session = (await command(socket, "Target.attachToTarget", {
                    "targetId": matches[0]["targetId"], "flatten": True,
                }))["sessionId"]
                expression = "(" + COMMAND + ")(" + json.dumps(fields) + ")"
                reply = await command(socket, "Runtime.evaluate", {
                    "expression": expression, "returnByValue": True, "timeout": 1000,
                }, session)
                result = reply.get("result", {}).get("value")
                if not isinstance(result, dict):
                    raise ValueError("browser_command_failed")
                if "error" in result:
                    code = result["error"]
                    if code in ("wrong_tab", "invalid_selector", "ambiguous_selector",
                                "element_missing", "element_unavailable", "input_failed"):
                        raise ValueError(code)
                    raise ValueError("browser_command_failed")
                answer = result.get("answer")
                return {"ok": True, **({"answer": answer[:32000]} if
                        fields["kind"] == "answer-box" and isinstance(answer, str) else {})}
        except (ConnectionClosed, TimeoutError, KeyError, TypeError, json.JSONDecodeError):
            raise ValueError("browser_unavailable") from None
        finally:
            if session:
                try:
                    async with asyncio.timeout(1):
                        await command(socket, "Target.detachFromTarget", {"sessionId": session})
                except (ConnectionClosed, TimeoutError, ValueError, KeyError):
                    pass

