"""One execution path for authenticated panel and API requests."""
import asyncio
from contextlib import closing

from api.catalog import options, resolve, routes
from api.memory import signature
from api.protocol import parse, Problem, delivered
from api.runner import execute
from api.options import uses_tools, output_format, tool_guide, unpack
from site_logs import activity
from trace_log import trace
from time import monotonic


async def chat(registry, browsers, data, identity, uid, emit, responses=False, runner=execute, finalize=None):
    turns, effort = parse(data,responses)
    owner, site = identity
    with closing(registry.connect()) as db:
        prefs = options(db)
        if uses_tools(data) or output_format(data)["type"] != "text":
            # Only normal text with optional tools can be exposed before validation.
            allow_text = output_format(data)["type"] == "text" and data.get("tool_choice","auto") == "auto"
            prefs = dict(prefs, structured=False, live=prefs["live"] and allow_text, contract=turns[-1][1])
            if uses_tools(data):
                prefs["tool_prompt"] = tool_guide(data,responses)
                if prefs["repair"]:
                    prefs["check_reply"] = lambda raw: unpack(raw,data,responses,uid)
        if owner == "panel" and not prefs["playground"]:
            raise ValueError("playground_disabled")
        config = resolve(db,dict(routes(db,site)),data["model"],effort)
        epoch = db.execute("SELECT enabled FROM api_options WHERE name='epoch'").fetchone()
        scope = signature([owner,data.get("user"),data["model"],effort,config["paths"],
                           config["selectors"],responses,prefs.get("contract"),epoch[0] if epoch else 0])
    device,url = config["site"]
    outcome = "failed"
    started = monotonic()
    diag = dict(stage="queue")
    prefs = dict(prefs,diagnostics=diag)
    formatted = None
    if finalize is not None:
        async def validate_reply(answer):
            nonlocal formatted
            diag["stage"] = "format"
            formatted = await asyncio.to_thread(finalize,answer)
            return delivered(formatted)
        prefs["validate_reply"] = validate_reply
    trace("api.plan",uid,turns=len(turns),tools=len(data.get("tools",[])),
          stream=bool(data.get("stream")),live=bool(emit and prefs["live"]),
          input_chars=sum(len(value) for _,value in turns),effort=effort is not None)
    try:
        async with asyncio.timeout(90):
            result = await runner(browsers,turns[-1][1],**config,turns=turns,prefs=prefs,scope=scope,emit=emit)
            if finalize is not None:
                if formatted is None:
                    await validate_reply(result)
                result = formatted
            outcome = "ok"
            return result
    except ValueError as exc:
        outcome = str(exc)
        if hasattr(exc,"reason"):
            diag["reason"] = exc.reason
            if outcome == "input_failed":
                outcome = "input_" + exc.reason
        if hasattr(exc,"actual"):
            diag["actual_chars"] = exc.actual
        raise
    except Problem as exc:
        outcome = exc.body["error"]["code"]
        if hasattr(exc,"reason"):
            diag["reason"] = exc.reason
            outcome = "reply_" + exc.reason
        raise
    except asyncio.CancelledError:
        outcome = "cancelled"
        raise
    except TimeoutError:
        outcome = "request_timeout"
        raise
    finally:
        event = "api-playground" if owner == "panel" else "api-response" if responses else "api-chat"
        trace("api.browser",uid,elapsed_ms=int(1000*(monotonic()-started)),**diag)
        activity(registry,dict(id=device,url=url,kind=diag["stage"]),event,outcome,uid)


async def playground(socket,registry,browsers,data,uid):
    import json
    async def emit(delta):
        await socket.send(json.dumps({"progress":delta}))
    try:
        body = dict(model=data.get("model"),messages=data.get("messages"),user=data.get("user"),
                    reasoning_effort=data.get("effort"))
        return {"answer":await chat(registry,browsers,body,("panel",None),uid,emit)}
    except Problem as exc:
        return {"error":exc.body["error"]["code"]}
    except TimeoutError:
        return {"error":"request_timeout"}
