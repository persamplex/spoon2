"""Run three fixed DOM operations on a single configured browser tab."""
import asyncio
import json
import secrets

from browser_tabs import command, configured_tab
from site_rules import detection, handle_hit
from system_rules import REPLY_TIMEOUT, trigger

ANSWER_STABLE_SECONDS = .35
KINDS = ("input-box", "send-button", "answer-box")
COMMAND = r"""({url, kind, selector, message, check, requireEmpty, final, snapshot, verifyInput, clearDraft, composer, apiDraft, toolPrompt, undoProbe, readBack}) => {
  if (location.origin !== new URL(url).origin) return {error: "wrong_tab"};
  const normalize = text => text.replace(/\r\n?/g, "\n").replace(/\u00a0/g, " ").trim();
  // EcoGPT renders a long paste as a card. Never compare its preview or
  // accept an editor containing additional text, files or other atoms.
  // Put the output contract in the actual composer, outside the attached transcript.
  const hint = ' Read the attached conversation and tool definitions. Answer the latest user or tool turn. ' + toolPrompt;
  const guide = toolPrompt && location.hostname === "ecogpt.com";
  function pastedText(el, withHint=false) {
    const doc = el.pmViewDesc?.node;
    const block = doc?.firstChild;
    const node = block?.firstChild;
    const chip = el.querySelector('[data-composer-pasted-text]');
    if (!chip || doc?.childCount !== 1 || block?.type.name !== "paragraph" ||
        block.childCount !== (withHint ? 2 : 1) || node?.type.name !== "pasted_text" ||
        (withHint && (!block.lastChild?.isText || block.lastChild.text !== hint || block.lastChild.marks.length)) ||
        chip.pmViewDesc?.node !== node || typeof node.attrs.text !== "string" ||
        el.querySelectorAll('[data-composer-pasted-text]').length !== 1 ||
        [...el.querySelectorAll('img,video,audio,[contenteditable=false]')].some(n => !chip.contains(n) && !n.matches("img.ProseMirror-separator:not([src])"))) return null;
    return node.attrs.text;
  }
  function sameInput(el) {
    if (el.matches("input,textarea")) return normalize(el.value) === normalize(message);
    if (el.querySelector('[data-composer-pasted-text],[contenteditable=false],img,video,audio')) {
      const full = pastedText(el,guide);
      return full !== null && full.replace(/\r\n?/g,"\n") === message.replace(/\r\n?/g,"\n");
    }
    return normalize(el.innerText) === normalize(message);
  }
  function generatedDraft(text) {
    if (!apiDraft || !text) return false;
    const marker = "Do not execute tools. Follow these settings. The format applies to the final content string. ";
    const start = text.lastIndexOf(marker);
    if (start < 0 || !text.includes("developer: Return only raw JSON. For a final answer use ")) return false;
    try {
      const settings = JSON.parse(text.slice(start + marker.length));
      return Array.isArray(settings.tools) && settings.tools.length > 0 &&
        typeof settings.parallel_tool_calls === "boolean" && !!settings.format;
    } catch { return false; }
  }
  const failed = (reason,el) => ({error:"input_failed", reason,
    actual:el ? (pastedText(el) ?? el.value ?? el.innerText ?? "").length : 0});
  const usable = el => el instanceof HTMLElement && !el.closest('[inert],[hidden],[aria-hidden=true]') &&
    el.checkVisibility({checkVisibilityCSS:true, checkOpacity:true});
  const controls = css => [...document.querySelectorAll(css)].filter(usable);
  const gap = location.hostname === "gapgpt.ir";
  // Older learned styles match the voice button while GapGPT's composer is empty.
  if (gap && kind === "send-button" && selector === "button.q-btn--standard")
    selector = ".composer-surface .composer-trailing button.submit-btn-v2";
  let matches;
  try {
    matches = kind === "answer-box" ? document.querySelectorAll(selector) : controls(selector);
    if (kind === "send-button" && composer && !check) {
      const inputs = controls(composer);
      if (inputs.length !== 1) return inputs.length ? {error:"ambiguous_selector"} : {error:"element_missing"};
      const input = inputs[0];
      if (!sameInput(input)) return failed("before_click",input);
      const group = input.closest(gap ? ".composer-surface" : "form,[data-composer],.composer-surface");
      if (group && (gap || location.hostname === "chats-ai.fastpass-panel.ir" || matches.length > 1))
        matches = matches.filter(el => group.contains(el));
    }
  }
  catch { return {error: "invalid_selector"}; }
  if (kind === "answer-box" && matches.length > 1 && gap)
    matches = [...matches].filter(el => !el.closest('[inert],[hidden],[aria-hidden=true]'));
  const responseBody = selector === "[data-chatgpt-assistant-response] [data-response-body]";
  if (responseBody && kind === "answer-box") matches = [...matches].filter(usable);
  let turnBusy = false, provisional = false;
  if (responseBody && kind === "answer-box" && location.hostname === "chats-ai.fastpass-panel.ir") {
    const turn = controls('[data-talvt-turn-state]').at(-1);
    const stopped = controls('form button[data-testid="stop-button"],form button[aria-label^="Stop" i]').length > 0;
    const state = turn?.getAttribute('data-talvt-turn-state');
    turnBusy = stopped || ['streaming','pending','thinking','generating','in_progress'].includes(state);
    // During thinking, the previous turn may still be the last rendered body.
    // Never present it as the new answer, even when the previous body changes.
    const accepted = !!turn?.querySelector('[data-accepted-prompt-id]');
    if (accepted && !turn.contains(matches.at(-1) || null)) {
      const active = !['complete','error','failed','cancelled'].includes(state);
      turnBusy = turnBusy || active;
      matches = [];
      // Fastpass mounts data-response-body only after streaming. The live
      // prose is separate from the activity title, role header and tools.
      if (snapshot && active) {
        const live = turn.querySelectorAll('[data-turn-response][data-local-conversation-final-assistant] ' +
          '[data-chatgpt-assistant-response] [data-dil-response][data-d-streaming-reveal]');
        const visible = [...live].filter(el => usable(el) && !el.closest('[data-turn-activity-window]'));
        if (visible.length === 1) {
          matches = visible;
          provisional = true;
        }
      }
    }
    if (snapshot && !matches.length) return {ok:true, answer:"", count:0,
      busy:turnBusy, waitingForBody:true, accepted};
  }
  if ((snapshot || responseBody || selector === ".ds-markdown") && kind === "answer-box" && matches.length)
    matches = [matches[matches.length-1]];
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
    if (readBack) {
      // A framework may replace the editor or normalize line breaks after the input event.
      return sameInput(element) ? {ok:true} : failed("readback_mismatch",element);
    }
    if (undoProbe) {
      if ((field ? element.value : element.innerText).trim() !== undoProbe) return {ok:true};
      if (field) {
        const proto = element instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
        Object.getOwnPropertyDescriptor(proto,"value").set.call(element,"");
        element.dispatchEvent(new Event("input",{bubbles:true}));
        return {ok:true};
      }
      clearDraft = true;
    }
    if (clearDraft) {
      // Text fields are overwritten by the native setter. Rich editors keep their own model.
      if (field) return {ok:true};
      const card = pastedText(element) ?? pastedText(element,true);
      const replaceCard = generatedDraft(card);
      if (!replaceCard && element.querySelector('img,video,audio,[contenteditable=false],[data-composer-pasted-text]'))
        return failed("protected_draft",element);
      if (!replaceCard && !element.innerText.trim()) return {ok:true};
      element.focus();
      const range = document.createRange();
      range.selectNodeContents(element);
      const selection = getSelection();
      if (document.activeElement === element) {
        selection.removeAllRanges();
        selection.addRange(range);
        if (document.activeElement === element && element.contains(selection.anchorNode)) {
          document.execCommand("delete", false);
        }
      }
      if (replaceCard && (!element.isConnected || element.querySelector("[data-composer-pasted-text]") || element.innerText.trim()))
        return failed("draft_clear",element);
      if (element.isConnected && element.innerText.trim()) {
        const paragraph = document.createElement("p");
        paragraph.append(document.createElement("br"));
        element.replaceChildren(paragraph);
        element.dispatchEvent(new InputEvent("input", {bubbles:true, inputType:"deleteContentBackward"}));
      }
      return {ok:true};
    }
    if (check) return {ok: true};
    if (requireEmpty && editable && element.querySelector('[contenteditable=false],[data-composer-pasted-text],img,video,audio'))
      return {error:"input_not_empty"};
    if (requireEmpty && !(field && verifyInput) && (field ? element.value : element.innerText).trim()) return {error: "input_not_empty"};
    element.focus();
    if (field) {
      const fieldType = element instanceof HTMLTextAreaElement ? HTMLTextAreaElement : HTMLInputElement;
      Object.getOwnPropertyDescriptor(fieldType.prototype, "value").set.call(element, message);
      element.dispatchEvent(new Event("input", {bubbles: true}));
      if (verifyInput && element.value !== message.replace(/\r\n?/g, "\n")) return failed("field_changed",element);
    } else {
      const original = element.innerText;
      const matchesMessage = () => element.isConnected && sameInput(element);
      const paste = (value=message) => {
        const data = new DataTransfer();
        data.setData("text/plain", value);
        const event = new ClipboardEvent("paste", {clipboardData:data, bubbles:true, cancelable:true});
        element.dispatchEvent(event);
        return event.defaultPrevented;
      };
      // A rich editor may treat newlines in insertText as separate Enter presses.
      const multiline = /[\r\n]/.test(message) && !original.trim();
      if (multiline && location.hostname === "gapgpt.ir" && element.matches(".app-composer-editor") &&
          !element.querySelector(":not(br)")) {
        // GapGPT restores a single text node. Chrome's insertText creates
        // div/br blocks whose rendered blank lines gain an extra newline.
        const text = message.replace(/\r\n?/g, "\n");
        element.replaceChildren(document.createTextNode(text));
        element.dispatchEvent(new InputEvent("input", {bubbles:true, inputType:"insertText", data:text}));
        return matchesMessage() ? {ok:true} : failed("insert_mismatch",element);
      }
      if (multiline) {
        const handled = paste();
        if (guide && pastedText(element)?.replace(/\r\n?/g,"\n") === message.replace(/\r\n?/g,"\n")) {
          paste(hint);
        }
        if (matchesMessage()) return {ok:true};
        if (handled || !element.isConnected || element.innerText !== original) return failed("paste_mismatch",element);
      }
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
      if (!element.isConnected || original.trim() || element.innerText !== original) return failed("insert_mismatch",element);

      if (!multiline) paste();
      if (!matchesMessage()) return failed("paste_mismatch",element);
    }
    return {ok: true};
  }
  if (kind === "send-button") {
    if (!element.matches('button, input[type=submit], input[type=button], [role=button], .ds-icon-button, [data-testid*=send i], [tabindex]:has(svg), div:has(> svg), span:has(> svg)') ||
        element.closest("a,nav,aside") ||
        (!check && (element.matches(":disabled, [aria-disabled=true], [data-disabled=true], .ds-icon-button--disabled") ||
          getComputedStyle(element).pointerEvents === "none" ||
          /(?:^|[-_ ])disabled(?:$| )/i.test(element.className) ||
          /stop generating|stop response|توقف|停止生成/i.test([element.title,element.getAttribute("aria-label"),element.dataset.testid].join(" "))))) return {error: "element_unavailable"};
    if (!check && gap && element.matches(".voice-mode-btn-v2")) return {error:"element_unavailable"};
    if (!check) element.click();
    return {ok: true};
  }
  if (element.matches("input,textarea,select") || element.isContentEditable) return {error: "element_unavailable"};
  if (check) return {ok: true};
  // EcoGPT appends its toolbar and sponsored footer inside the same assistant turn.
  const bodies = element.querySelectorAll(':scope > .answer-measure, :scope > [data-prose]');
  const content = bodies.length === 1 ? bodies[0] : element;
  const busy = '[aria-busy=true],[data-streaming=true]';
  // EcoGPT renders a separate Thinking placeholder before the prose exists.
  // Its stop control stays active across pauses even without aria-busy.
  const eco = location.hostname === "ecogpt.com" && element.matches('[data-role=assistant]');
  // The recorded selector can match only the last assistant. Count actual
  // turns so two consecutive identical replies are still distinguishable.
  const count = document.querySelectorAll(eco ? '[data-role=assistant]' : selector).length + Number(provisional);
  const pending = eco && bodies.length !== 1;
  const gapBusy = gap && [...document.querySelectorAll(".composer-trailing button.submit-btn-v2")].some(
    button => usable(button) && (button.querySelector("i")?.textContent.trim() === "stop" ||
      /توقف پاسخ|stop (generating|response)/i.test(button.getAttribute("aria-label") || "")));
  const generating = turnBusy || gapBusy || pending || !!(eco && document.querySelector('[data-testid="composer-stop"]')) ||
    !!(content.closest(busy) || content.querySelector(busy));
  if (final && generating) return {ok:true};
  if (pending) return snapshot ? {ok:true,answer:"",count,
    busy:true,waitingForBody:true} : {ok:true,answer:""};
  let text = content.innerText;
  if (gap && content.querySelector("pre > .code-header")) {
    // GapGPT puts a copy button and a language label inside each pre.
    // Read the code verbatim when it is the entire answer, preserving mixed prose otherwise.
    const blocks = content.querySelectorAll("pre");
    const code = blocks[0].querySelector(":scope > code");
    if (blocks.length === 1 && code && text.trim() === blocks[0].innerText.trim()) {
      text = code.textContent;
    } else {
      for (const header of content.querySelectorAll("pre > .code-header")) {
        const label = header.innerText;
        if (label) text = text.replace(label + "\n", "");
      }
    }
  }
  if ((snapshot || final) && text.length > 32000) return {error:"answer_too_long"};
  if (!snapshot) return {ok:true, answer:text.slice(0,32000)};
  return {ok: true, answer: text.slice(0,32000),
          count, busy: generating, ...(provisional ? {provisional:true} : {})};
}"""


def validate_selector(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 500:
        raise ValueError("invalid_selector")
    return value.strip()


AVAILABILITY = """url => {
  if (document.documentURI.startsWith("chrome-error://")) return {failedLoad:true};
  if (location.origin !== new URL(url).origin) return {error:"wrong_tab"};
  if (!navigator.onLine || performance.getEntriesByType("navigation")[0]?.responseStatus >= 500)
    return {unavailable:true};
  return null;
}"""


async def evaluate(tab, fields, *, browser=None, rules=(), system=None):
    socket, session = tab
    expression = "(" + COMMAND + ")(" + json.dumps(fields) + ")"
    checks = []
    if system and "site_unavailable" in system:
        split = system.get("css_before_load_error", 0)
        if split:
            checks.append(detection(fields["url"], rules[:split]))
        checks.append(f"({AVAILABILITY})({json.dumps(fields['url'])})")
        if rules[split:]:
            checks.append(detection(fields["url"], rules[split:], split))
    elif rules:
        checks.append(detection(fields["url"], rules))
    expression = " || ".join([*checks, expression])
    async with asyncio.timeout(3):
        reply = await command(socket, "Runtime.evaluate", {
            "expression": expression, "returnByValue": True, "timeout": 1000,
        }, session)
    result = reply.get("result", {}).get("value")
    if not isinstance(result, dict):
        raise ValueError("browser_command_failed")
    if system and (result.get("failedLoad") or result.get("unavailable")):
        await trigger("site_unavailable", system, tab, browser, fields["url"],
                      failed_load=bool(result.get("failedLoad")))
    if "hit" in result:
        index = result["hit"]
        if type(index) is not int or not 0 <= index < len(rules):
            raise ValueError("browser_command_failed")
        await handle_hit(tab, browser, fields["url"], rules[index])
    if "error" in result:
        code = result["error"]
        if code == "input_failed":
            error = ValueError(code)
            reason = result.get("reason")
            if (fields["kind"] == "input-box" and fields.get("message") and not fields.get("readBack")
                    and reason in ("paste_mismatch", "insert_mismatch", "field_changed")):
                # Read only. Retyping here could append a second copy to a pending update.
                for delay in (.04, .1, .2):
                    await asyncio.sleep(delay)
                    try:
                        return await evaluate(tab, dict(fields, readBack=True), browser=browser,
                                              rules=rules, system=system)
                    except ValueError as exc:
                        if str(exc) not in ("element_missing", "element_unavailable", "input_failed"):
                            raise
                        if hasattr(exc, "actual"):
                            result["actual"] = exc.actual
            if reason in ("protected_draft","draft_clear","field_changed","paste_mismatch",
                          "insert_mismatch","composer_count","before_click"):
                error.reason = reason
            actual = result.get("actual")
            if type(actual) is int and 0 <= actual <= 10_000_000:
                error.actual = actual
            raise error
        if code in ("wrong_tab", "invalid_selector", "ambiguous_selector",
                    "element_missing", "element_unavailable", "input_failed", "input_not_empty", "answer_too_long"):
            raise ValueError(code)
        raise ValueError("browser_command_failed")
    if result.get("ok") is not True:
        raise ValueError("browser_command_failed")
    answer = result.get("answer")
    if fields.get("snapshot") and isinstance(answer,str):
        return dict(answer=answer[:32000],busy=result.get("busy",False),count=result.get("count",1),
                    provisional=result.get("provisional") is True,
                    accepted=result.get("accepted") is True,
                    waiting_for_body=result.get("waitingForBody") is True)
    return {"ok": True, **({"answer": answer[:32000]} if
            fields["kind"] == "answer-box" and isinstance(answer, str) else {})}


async def run_on_tab(browser, fields, rules=(), *, system=None, answer_selector=""):
    url, kind = fields["url"], fields["kind"]
    async with configured_tab(browser, url) as tab:
        if fields["check"]:
            readonly = {"site_unavailable": "report"} if system and "site_unavailable" in system else None
            return await evaluate(tab, fields, browser=browser, rules=rules, system=readonly)
        if not system or "no_reply" not in system:
            return await evaluate(tab, fields, browser=browser, rules=rules, system=system)
        target = browser.action_tabs[url.split("#", 1)[0]]
        pending = browser.pending_replies
        baseline = ""
        if kind == "send-button" and answer_selector:
            try:
                before = await evaluate(tab, {"url": url, "kind": "answer-box", "selector": answer_selector})
                baseline = before.get("answer", "").strip()
            except ValueError as exc:
                if str(exc) not in ("element_missing", "element_unavailable", "wrong_tab"):
                    raise
        try:
            result = await evaluate(tab, fields, browser=browser, rules=rules, system=system)
        except ValueError as exc:
            if kind != "answer-box" or target not in pending or str(exc) not in ("element_missing", "element_unavailable"):
                raise
            result = None
        now = asyncio.get_running_loop().time()
        if kind == "send-button":
            pending[target] = (now + REPLY_TIMEOUT, hash(baseline))
        if kind == "answer-box" and target in pending:
            deadline, previous = pending[target]
            answer = (result or {}).get("answer", "").strip()
            if answer and hash(answer) != previous:
                pending.pop(target)
            elif now >= deadline:
                pending.pop(target)
                await trigger("no_reply", system, tab, browser, url)
            else:
                return {"ok": True, "answer": ""}
        return result


def challenge_message(number):
    # Exercise the double newline used between the prompt and the API response contract.
    return "Reply with exactly the number below and nothing else.\n\n" + number


async def verify_chat(browser, url, selectors, *, rules=(), system=None):
    async with configured_tab(browser, url) as tab:
        async def run(kind, **fields):
            return await evaluate(tab, {"url": url, "kind": kind, "selector": selectors[kind], **fields},
                                  browser=browser, rules=rules, system=system)

        await run("input-box", check=True)
        try:
            baseline = (await run("answer-box")).get("answer", "").strip()
        except ValueError as exc:
            if str(exc) != "element_missing":
                raise
            baseline = ""
        number = str(100000 + secrets.randbelow(900000))
        if number == baseline:
            number = str(100000 + (int(number) - 99999) % 900000)
        message = challenge_message(number)
        await run("input-box", requireEmpty=True, message=message)
        loop = asyncio.get_running_loop()
        ready_until = loop.time() + 3
        while True:
            try:
                await run("send-button", composer=selectors["input-box"], message=message)
                break
            except ValueError as error:
                if str(error) not in ("element_unavailable", "element_missing") or loop.time() >= ready_until:
                    raise
                await asyncio.sleep(.25)
        ends = loop.time() + REPLY_TIMEOUT
        received = False
        matched_at = None
        while loop.time() < ends:
            try:
                answer = (await run("answer-box", final=True)).get("answer", "").strip()
                if answer and answer != baseline:
                    received = True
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
            await asyncio.sleep(.15 if matched_at is not None else .25)
        if not received:
            await trigger("no_reply", system or {}, tab, browser, url)
        raise ValueError("answer_not_verified")
