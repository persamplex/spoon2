"""Find selectors from one user-driven chat turn without collecting chat text."""
import asyncio
import json
import secrets

from websockets.exceptions import ConnectionClosed

from site_browser_actions import KINDS, command, configured_tab, evaluate, validate_selector

LEARN = r"""({url, key}) => new Promise(resolve => {
  const page = () => location.href.split("#")[0];
  const expected = new URL(url).href.split("#")[0];
  if (page() !== expected) {
    resolve({error: "wrong_tab"});
    return;
  }
  const selectors = {};
  const answers = [
    '[data-message-author-role="assistant"]', '[data-role="assistant"]',
    '[data-testid="assistant-answer"]', '[data-testid="assistant-message"]',
    '.assistant-answer', '.assistant-message'
  ];
  const send = 'button[data-testid*="send" i], button[aria-label^="Send" i], ' +
    'button[aria-label*="ارسال"], button[type="submit"], input[type="submit"], [role=button][aria-label^="Send" i]';
  let input, submitted = false;
  function selector(element, latest = false) {
    const bases = [];
    for (const name of latest ? ["data-message-author-role", "data-role", "data-testid"] : ["id", "data-testid", "name", "aria-label"]) {
      const value = element.getAttribute(name);
      if (value && value.length < 90) bases.push(`[${name}=${CSS.escape(value)}]`);
    }
    if (latest) bases.push(...answers.filter(base => element.matches(base)));
    if (!latest && element.matches('textarea,[role=textbox],button[type=submit],input[type=submit]')) {
      bases.push(element.localName, ...['[role="textbox"]', 'button[type="submit"]',
        'input[type="submit"]'].filter(base => element.matches(base)));
    }
    for (const base of bases) {
      // Latest-answer selectors must continue to point at the newest sibling.
      const candidate = latest ? `${base}:nth-last-child(1 of ${base})` : base;
      const matches = document.querySelectorAll(candidate);
      if (matches.length === 1 && matches[0] === element) return candidate;
    }
  }

  function onInput(event) {
    if (!event.isTrusted || submitted || page() !== expected) return;
    const field = event.target.closest('textarea,input[type=text],input[type=search],[contenteditable=true]');
    if (!field) return;
    input = field;
    const value = selector(field);
    if (value) selectors["input-box"] = value;
    else delete selectors["input-box"];
  }

  function start(button) {
    if (submitted) return;
    submitted = true;
    const value = button && selector(button);
    if (value) selectors["send-button"] = value;
  }

  function onClick(event) {
    if (!event.isTrusted || !input || page() !== expected) return;
    const button = event.target.closest("button,[role=button],input[type=submit]");
    if (button && (button.matches(send) || button.form && button.form === input.closest("form"))) start(button);
  }

  function onKey(event) {
    if (!event.isTrusted || page() !== expected || !input?.contains(event.target) ||
        event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    const matches = [...(input.closest("form") || document).querySelectorAll(send)]
      .filter(button => button.getClientRects().length);
    start(matches.length === 1 ? matches[0] : null);
  }

  function finish(result) {
    clearTimeout(deadline);
    observer.disconnect();
    for (const [type, handler] of listeners) document.removeEventListener(type, handler, true);
    delete globalThis[key];
    resolve(result);
  }

  const observer = new MutationObserver(records => {
    if (page() !== expected) {
      finish({error: "wrong_tab"});
      return;
    }
    if (!submitted) return;
    for (const base of answers) {
      const element = [...document.querySelectorAll(base)].at(-1);
      if (!element?.getClientRects().length || !element.textContent.trim()) continue;
      const changed = records.some(record => element.contains(record.target) ||
        [...record.addedNodes].some(node => node === element || node.contains(element)));
      if (!changed) continue;
      const value = selector(element, true);
      if (!value) continue;
      selectors["answer-box"] = value;
      finish({selectors});
      return;
    }
  });
  const listeners = [["input", onInput], ["click", onClick], ["keydown", onKey]];
  for (const [type, handler] of listeners) document.addEventListener(type, handler, true);
  observer.observe(document.documentElement, {subtree: true, childList: true, characterData: true});
  const deadline = setTimeout(() => finish({selectors}), 45000);
  globalThis[key] = () => finish({selectors: {}});
})"""


async def install_observer(socket, session, url, key, result_key):
    expected = json.dumps(url.split("#", 1)[0])
    args = json.dumps({"url": url, "key": key})
    expression = (
        f'location.href.split("#")[0] === {expected} && document.readyState !== "loading" && '
        f'Boolean(globalThis[{result_key}] = ({LEARN})({args}))'
    )
    try:
        async with asyncio.timeout(9):
            while True:
                ready = await command(socket, "Runtime.evaluate", {
                    "expression": expression, "returnByValue": True,
                }, session)
                if ready.get("result", {}).get("value") is True:
                    return
                await asyncio.sleep(.2)
    except TimeoutError:
        raise ValueError("site_not_ready") from None


async def learn_chat(browser, url, on_ready=None):
    async with configured_tab(browser, url, open_missing=True) as tab:
        socket, session = tab
        key = "__spoon_learning_" + secrets.token_hex(12)
        result_key = json.dumps(key + "_result")
        try:
            await install_observer(socket, session, url, key, result_key)
            if on_ready:
                await on_ready()
            async with asyncio.timeout(49):
                reply = await command(socket, "Runtime.evaluate", {
                    "expression": f"globalThis[{result_key}]", "awaitPromise": True, "returnByValue": True,
                }, session)
        finally:
            try:
                async with asyncio.timeout(1):
                    await command(socket, "Runtime.evaluate", {
                        "expression": f"globalThis[{json.dumps(key)}]?.(); delete globalThis[{result_key}];",
                    }, session)
            except (ConnectionClosed, TimeoutError, ValueError, KeyError):
                # The page's deadline also removes listeners after a disconnected session.
                pass
        result = reply.get("result", {}).get("value")
        if not isinstance(result, dict):
            raise ValueError("browser_command_failed")
        if result.get("error") == "wrong_tab":
            raise ValueError("wrong_tab")
        selectors = result.get("selectors")
        if not isinstance(selectors, dict):
            raise ValueError("browser_command_failed")
        passed = {}
        for kind in KINDS:
            if kind not in selectors:
                continue
            selector = validate_selector(selectors[kind])
            try:
                await evaluate(tab, {"url": url, "kind": kind, "selector": selector, "check": True})
            except ValueError as error:
                if str(error) not in ("ambiguous_selector", "element_missing", "element_unavailable"):
                    raise
            else:
                passed[kind] = selector
        return passed
