"""One execution path for authenticated panel and API requests."""
import asyncio
from contextlib import closing

from api.catalog import options, resolve, routes
from api.memory import signature
from api.protocol import parse, Problem
from api.runner import execute
from api.options import uses_tools, output_format
from site_logs import activity


async def chat(registry, browsers, data, identity, uid, emit, responses=False, runner=execute):
    turns, effort = parse(data,responses)
    owner, site = identity
    with closing(registry.connect()) as db:
        prefs = options(db)
        if uses_tools(data) or output_format(data)["type"] != "text":
            prefs = dict(prefs, structured=False, memory=False, live=False)
        if owner == "panel" and not prefs["playground"]:
            raise ValueError("playground_disabled")
        config = resolve(db,dict(routes(db,site)),data["model"],effort)
        epoch = db.execute("SELECT enabled FROM api_options WHERE name='epoch'").fetchone()
        scope = signature([owner,data.get("user"),data["model"],effort,config["paths"],
                           config["selectors"],epoch[0] if epoch else 0])
    device,url = config["site"]
    outcome = "failed"
    try:
        async with asyncio.timeout(90):
            result = await runner(browsers,turns[-1][1],**config,turns=turns,prefs=prefs,scope=scope,emit=emit)
            outcome = "ok"
            return result
    except ValueError as exc:
        outcome = str(exc)
        raise
    except TimeoutError:
        outcome = "request_timeout"
        raise
    finally:
        event = "api-playground" if owner == "panel" else "api-response" if responses else "api-chat"
        activity(registry,dict(id=device,url=url),event,outcome,uid)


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
