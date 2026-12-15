"""Independent browser turns shared by the API and Playground."""
import asyncio
import json
from contextlib import nullcontext
from urllib.parse import urlsplit
from types import SimpleNamespace
from time import monotonic

from api.keys import digest
from api.memory import continuation, remember, request_tab
from api.page_pool import FASTPASS, claim_idle, remember_input
from api.protocol import render, Problem
from api.reply import CORRECT, FORMAT, Output, decode, partial
from browser_tabs import attached, command, pages, web_origin
from site_browser_actions import evaluate
from site_choices import apply_steps
from sites import connected_browser
from system_rules import REPLY_TIMEOUT, device_guard, trigger


# Read-only diagnostics after a slow project navigation, before any input.
EDITOR_STATE = """url => {
  if (location.href !== new URL(url).href) return 'redirected';
  if (document.querySelector('input[type=password],dialog[open],[aria-modal=true]')) return 'blocked';
  if (document.querySelector('[contenteditable=true],textarea')) return 'different_editor';
  if (document.readyState !== 'complete' || !document.body?.childElementCount ||
      document.querySelector('main [aria-busy=true],main [role=progressbar]')) return 'loading';
  return 'absent';
}"""


async def prepare_editor(run, tab, url, fresh, diag):
    # Keep background rendering active across SPA hydration, menus and streaming.
    # Chrome drops this override on detach. Never activate the user's tab.
    if urlsplit(url).hostname in (FASTPASS, "gapgpt.ir"):
        try:
            await command(tab[0], "Emulation.setFocusEmulationEnabled", {"enabled": True}, tab[1])
            diag["focus_emulated"] = True
        except ValueError as exc:
            if str(exc) != "browser_command_failed":
                raise
            diag["focus_emulated"] = False
    try:
        await wait_control(run, "input-box", 22, check=True, fresh=fresh)
    except ValueError as exc:
        if str(exc) in ("element_missing", "element_unavailable", "wrong_tab"):
            diag["missing_control"] = "input-box"
        if fresh and urlsplit(url).hostname == FASTPASS and str(exc) == "element_missing":
            result = await command(tab[0],"Runtime.evaluate",{
                "expression":f"({EDITOR_STATE})({json.dumps(url)})", "returnByValue":True, "timeout":500,
            }, tab[1])
            state = result.get("result",{}).get("value")
            if state in ("loading","blocked","redirected","different_editor","absent"):
                diag["editor_state"] = state
            if state == "loading":
                await wait_control(run, "input-box", 10, check=True, fresh=True)
                diag["editor_state"] = "recovered"
                diag.pop("missing_control",None)
                return
        raise


async def wait_control(run, kind, timeout, *, fresh=False, **fields):
    # A new target can still be on its initial blank or redirect document.
    retry = {"element_missing", "element_unavailable"}
    if fresh and kind == "input-box" and fields.get("check"):
        retry.update(("wrong_tab", "browser_command_failed"))
    until = monotonic() + timeout
    while True:
        try:
            return await run(kind, **fields)
        except ValueError as exc:
            # Retry only explicit pre-click failures, never a lost acknowledgement.
            if str(exc) not in retry or monotonic() >= until:
                raise
            await asyncio.sleep(.2)


async def snapshot(run):
    try:
        return await run("answer-box",snapshot=True)
    except ValueError as exc:
        if str(exc) not in ("element_missing","element_unavailable"):
            raise
        return dict(answer="",count=0,busy=False)


async def submit(run, message, composer, *, reserved=False):
    try:
        await run("input-box", message=message, requireEmpty=True, verifyInput=not reserved)
    except ValueError as exc:
        if reserved or str(exc) != "input_not_empty":
            raise
        await run("input-box", clearDraft=True,apiDraft=True)
        await asyncio.sleep(.2)
        await run("input-box", message=message, requireEmpty=True, verifyInput=True)
    await wait_control(run, "send-button", 4, composer=composer, message=message)


async def receive(run, tab, context, url, system, before, output, prefs):
    start = monotonic()
    deadline = start + REPLY_TIMEOUT
    diag = prefs.get("diagnostics",{})
    last, since = "", monotonic()
    gap = urlsplit(url).hostname == "gapgpt.ir"
    fastpass = urlsplit(url).hostname == FASTPASS
    stopped_at = None
    saw_busy = False
    live = prefs["live"] and output.emit is not None
    pending_prefix = ""
    while monotonic() < deadline:
        started = monotonic()
        current = await snapshot(run)
        raw = current["answer"]
        if current.get("waiting_for_body"):
            diag["placeholder_samples"] = diag.get("placeholder_samples",0) + 1
            if current.get("accepted"):
                diag["prompt_accepted"] = True
        if gap or fastpass:
            if current["busy"]:
                saw_busy, stopped_at = True, None
            elif saw_busy and stopped_at is None:
                stopped_at = monotonic()
        if current["busy"]:
            diag["busy_samples"] = diag.get("busy_samples",0) + 1
            if urlsplit(url).hostname == "ecogpt.com":
                deadline = start + max(REPLY_TIMEOUT, 70)
            elif fastpass:
                # Only a live generation signal earns a longer wait. Bound it
                # inside the outer request budget and never re-click Send.
                deadline = max(deadline, min(start + 65, prefs.get("started_at",start) + 84))
        changed = raw != last
        if changed:
            last, since = raw, monotonic()
        if raw.strip() and (raw != before["answer"] or current["count"] > before["count"]):
            diag.setdefault("first_text_ms",int(1000*(monotonic()-start)))
            diag.setdefault("first_response_ms", int(1000*(monotonic()-prefs.get("started_at",start))))
            if changed:
                # A growing reply is making progress even on sites without aria-busy.
                deadline = max(deadline, min(start + 75, since + 8))
            if live and changed:
                # The first live list marker can disappear on the next render.
                # Append-only streams require confirmation by a growing prefix.
                preview = raw
                if current.get("provisional") and not prefs.get("replace_preview"):
                    preview = pending_prefix if raw.startswith(pending_prefix) else ""
                    pending_prefix = raw
                else:
                    pending_prefix = ""
                if prefs.get("tool_prompt"):
                    # Never stream the website envelope or unvalidated tool arguments.
                    body = preview.lstrip()
                    preview = partial(body.split("\n",1)[-1] if body.startswith("```") else body)
                    # A short provisional string can be replaced by a function call.
                    if not output.sent and len(preview) < 8:
                        preview = ""
                elif prefs["structured"]:
                    preview = partial(preview)
                sent = output.sent
                if prefs.get("replace_preview") and not preview.startswith(output.sent):
                    await output.emit({"replace": preview})
                    output.sent = preview
                    diag["preview_rewrites"] = diag.get("preview_rewrites",0) + 1
                else:
                    await output.write(preview)
                if sent != output.sent:
                    diag["stream_chunks"] = diag.get("stream_chunks",0) + 1
                    if current.get("provisional"):
                        diag["live_body_chunks"] = diag.get("live_body_chunks",0) + 1
            valid = not current["busy"] and prefs["structured"] and decode(raw)
            # Some sites pause between chunks while Stop is still present.
            # Allow the final render to settle after that control disappears.
            stable = .35 if valid or stopped_at is not None else 1.25
            if not current["busy"] and monotonic() - max(since, stopped_at or since) >= stable:
                return current
        # Include the CDP round trip in the live sampling budget.
        interval = .04 if live else .15
        if current.get("waiting_for_body"):
            interval = .14
        elif live and not prefs.get("panel_text") and monotonic() - since > .4:
            interval = .085
        await asyncio.sleep(max(0, interval - (monotonic() - started)))
    if current["busy"] or (last and last != before["answer"]):
        raise ValueError("answer_incomplete")
    await trigger("no_reply",system,tab,context,url)


async def execute(browsers, latest, *, site, selectors, paths, rules, system, turns, prefs, scope, emit):
    device, url = site
    output = Output(emit if prefs.get("live",True) else None)
    diag = prefs.get("diagnostics",{})
    started = monotonic()
    prefs["started_at"] = started
    def stage(name):
        elapsed = int(1000*(monotonic()-started))
        diag["stage"] = name
        diag.setdefault("timings_ms",{}).setdefault(name,elapsed)
    with device_guard(system):
        browser = connected_browser(browsers, device, shared=True)
        async with browser.api_pool.acquire(browser) as channel:
            stage("tab")
            context = SimpleNamespace(action_tabs={url.split("#",1)[0]:"api:"+url},
                                      recovery_until=browser.recovery_until)

            async def run(kind, **fields):
                stage("ready" if fields.get("check") else "clear" if fields.get("clearDraft") else kind)
                if kind == "answer-box":
                    diag["snapshots"] = diag.get("snapshots",0) + 1
                return await evaluate(tab, dict(url=url,kind=kind,selector=selectors[kind],
                                      toolPrompt=prefs.get("tool_prompt",False),**fields),
                                      browser=context, rules=rules, system=system)

            history = turns[:-1] if prefs.get("contract") else turns
            target, offset, previous = continuation(browser,scope,history,prefs) if prefs["memory"] else (None,0,None)
            if target:
                page = (await pages(browser,channel=channel)).get(target)
                if page and web_origin(page["url"]) == web_origin(url):
                    async with attached(channel,target) as tab:
                        check = await snapshot(run)
                        if check["busy"] or digest(check["answer"]) != previous:
                            target = None
                else:
                    target = None
            reuse = bool(target)
            diag["reused"] = reuse
            if not reuse and prefs.get("idle_page"):
                stage("idle")
                target = await claim_idle(browser,channel,url,selectors["input-box"],diag)
                diag["preloaded"] = bool(target)
            diag["tab_source"] = "conversation" if reuse else "idle" if target else "new"
            async with request_tab(browser,url,target,channel) as (target,tab):
                await prepare_editor(run,tab,url,not reuse,diag)
                pending = list(history[offset:]) if reuse else turns
                diag["history_skipped"] = offset if reuse else 0
                if reuse and prefs.get("contract"):
                    # Tool schemas already live in this tab. Preserve the role of tool outputs.
                    pending.append(("developer",prefs.get("tool_prompt") or prefs["contract"]))
                stage("render")
                message = render(pending)
                gap = urlsplit(url).hostname == "gapgpt.ir"
                fastpass = urlsplit(url).hostname == FASTPASS
                if prefs["structured"]:
                    # Inline Markdown typography can change JSON quotes. GapGPT
                    # renders a fenced block as a verbatim code node.
                    message += "\n\n" + (FORMAT.replace("raw JSON, no markdown", "one fenced json code block") if gap else FORMAT)
                for attempt in range(2):
                    diag.update(attempt=attempt+1,message_chars=len(message))
                    # EcoGPT tabs share preferences and drafts. Release on click
                    # acknowledgement so independent answers can still stream together.
                    eco = urlsplit(url).hostname == "ecogpt.com"
                    stage("composer_queue")
                    async with browser.api_pool.eco_composer if eco else nullcontext():
                        if not attempt:
                            if not reuse:
                                for name,path in zip(("models","thinking"),paths):
                                    if path:
                                        stage(name)
                                        await apply_steps(tab,url,path,diagnostics=diag)
                            before = await snapshot(run)
                            if fastpass and before["busy"]:
                                raise ValueError("browser_busy")
                            if reuse and digest(before["answer"]) != previous:
                                raise ValueError("conversation_changed")
                        await submit(run,message,selectors["input-box"],
                                     reserved=bool(diag.get("preloaded") or fastpass))
                        stage("sent")
                    before = await receive(run,tab,context,url,system,before,output,prefs)
                    stage("decode")
                    raw = before["answer"]
                    if fastpass and not reuse and not attempt:
                        remember_input(browser,url,message)
                    diag["reply_chars"] = len(raw)
                    if not attempt and prefs.get("check_reply"):
                        try:
                            await asyncio.to_thread(prefs["check_reply"],raw)
                        except Problem as exc:
                            if exc.body["error"]["code"] != "invalid_model_json":
                                raise
                            diag["repair_reason"] = exc.reason
                            message = ("Reformat your previous response only. No tool ran. "
                                       "Validation error: " + exc.reason + ". " + prefs["tool_prompt"])
                            continue
                    answer = decode(raw) if prefs["structured"] else raw
                    if answer:
                        if not prefs.get("contract"):
                            # A rendered markdown block may replace an earlier preview.
                            # Only the panel can replace that preview with the final answer.
                            await output.write(answer, final=not prefs.get("panel_text"))
                        reply = await prefs["validate_reply"](answer) if prefs.get("validate_reply") else [("assistant",answer)]
                        if prefs["memory"] and reply:
                            remember(browser,target,url,scope,history+reply,raw)
                        return answer
                    if attempt or not prefs["repair"]:
                        raise ValueError("invalid_model_json")
                    message = CORRECT.replace("raw JSON, no markdown", "one fenced json code block") if gap else CORRECT
