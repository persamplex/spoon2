"""HTTP boundary for the Spoon2 text API. Shares the bridge event loop."""
import asyncio
from contextlib import asynccontextmanager, closing
import json
from time import monotonic

from aiohttp import web
from websockets.exceptions import ConnectionClosed

from api.keys import authenticate
from api.catalog import routes, verified
from api.protocol import Problem, Frames
from api.options import live_prefix
from api.service import chat
from api.runner import execute
from site_rules import RuleHit
from trace_log import trace, trace_id

OUTCOME = web.RequestKey("outcome", str)

STATUS = {"invalid_model_json":502,"stream_changed":502,"conversation_changed":409,"browser_busy":429,"offline":503,"browser_unavailable":503,"no_reply":504,
          "answer_incomplete":504, "model_not_found":404,"unsupported_effort":400}


def create_api(connections, runner=execute):
    registry = connections.registry

    async def dispatch(request, uid, headers):
        identity = authenticate(registry, request.headers.get("Authorization", ""))
        if not identity or len(request.headers.getall("Authorization",[])) != 1:
            headers["WWW-Authenticate"] = "Bearer"
            raise Problem("invalid_api_key","Invalid or revoked API key.",status=401)
        path = request.path
        models_route = path == "/v1/models" or path.startswith("/v1/models/")
        if not models_route and path not in ("/v1/chat/completions","/v1/responses"):
            raise Problem("not_found","Unknown endpoint.",status=404)
        if request.method != ("GET" if models_route else "POST"):
            raise Problem("method_not_allowed","Unsupported HTTP method.",status=405)
        responses = path == "/v1/responses"
        if not models_route:
            if request.content_type != "application/json" or request.headers.get("Content-Encoding","identity") != "identity":
                raise Problem("invalid_content_type","Send uncompressed application/json.",status=415)
            try:
                async with asyncio.timeout(10):
                    data = json.loads((await request.read()).decode("utf-8"))
                    json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
            except (ValueError,RecursionError):
                raise Problem("invalid_json","Invalid JSON body.") from None
        _, site = identity
        with closing(registry.connect()) as db:
            if not models_route and authenticate(registry, request.headers["Authorization"]) != identity:
                raise Problem("invalid_api_key", "Revoked API key.", status=401)
            if site and not verified(db, site):
                raise Problem("unverified_site","Verify the site again in Spoon2.",status=403)
            if models_route:
                models = dict(routes(db,site))
                if models:
                    models["auto"] = None
                records = {m:dict(id=m,object="model",created=0,owned_by="spoon2") for m in models}
                if path == "/v1/models":
                    return dict(object="list",data=list(records.values()))
                model = path.removeprefix("/v1/models/")
                if model not in records:
                    raise Problem("model_not_found","Model unavailable.","model",404)
                return records[model]
        if isinstance(data,dict):
            data = {k:v for k,v in data.items() if v is not None}
        frames = Frames(uid,data,responses)
        stream = web.StreamResponse(headers={**headers,"Content-Type":"text/event-stream","X-Accel-Buffering":"no"})

        seen = sent = ""
        chunks = 0
        start = monotonic()

        async def emit(delta):
            nonlocal seen, sent, chunks
            seen += delta
            prefix = await asyncio.to_thread(live_prefix,seen,data)
            if not prefix.startswith(sent):
                raise ValueError("stream_changed")
            if len(prefix) == len(sent):
                return
            if not stream.prepared:
                await stream.prepare(request)
            for block in frames.blocks(prefix[len(sent):]):
                await stream.write(block)
            if not chunks:
                trace("api.first_delta",uid,elapsed_ms=int(1000*(monotonic()-start)))
            sent = prefix
            chunks += 1

        streaming = isinstance(data,dict) and data.get("stream")
        try:
            result = await chat(registry,connections.native_browsers,data,identity,uid,
                                emit if streaming else None,responses,runner,finalize=frames.result)
            if not streaming:
                return result
            if responses:
                text = result["output"][0].get("content",[{"text":""}])[0]["text"]
            else:
                text = result["choices"][0]["message"]["content"] or ""
            if not text.startswith(sent):
                raise ValueError("stream_changed")
        except Exception as exc:
            if stream.prepared:
                request[OUTCOME] = "stream_interrupted"
                error = {"error":{"message":"Website response interrupted.","code":"stream_interrupted",
                                  "type":"server_error","param":None}}
                await stream.write(("data: "+json.dumps(error)+"\n\n").encode())
                await stream.write_eof()
                return stream
            if isinstance(exc,RuleHit):
                raise Problem("site_rule","Website rule stopped the request.",status=502) from exc
            raise
        if not stream.prepared:
            await stream.prepare(request)
        for block in frames.blocks(text[len(sent):],result):
            await stream.write(block)
        trace("api.stream",uid,live_deltas=chunks,elapsed_ms=int(1000*(monotonic()-start)))
        await stream.write_eof()
        return stream

    async def handle(request):
        uid, start = trace_id(), monotonic()
        reply = None
        headers = {"x-request-id":"req_"+uid,"Cache-Control":"no-store","x-should-retry":"false"}
        try:
            result = await dispatch(request,uid,headers)
            reply = result if isinstance(result, web.StreamResponse) else web.json_response(result,headers=headers)
        except Exception as exc:
            if isinstance(exc, Problem):
                error = exc
            elif isinstance(exc, web.HTTPRequestEntityTooLarge):
                error = Problem("request_too_large","Maximum body size is 256 KiB.",status=413)
            elif isinstance(exc, TimeoutError):
                error = Problem("request_timeout","Request timed out.",status=504)
            elif isinstance(exc, (ValueError,ConnectionClosed)):
                code = str(exc) if isinstance(exc,ValueError) else "browser_unavailable"
                if code not in STATUS and code not in ("option_missing","wrong_tab","element_missing",
                        "element_unavailable","ambiguous_selector","input_not_empty","input_failed","answer_too_long"):
                    code = "upstream_error"
                message = code.replace("_"," ").capitalize()+"."
                if code == "input_failed":
                    message = ("Composer contains a protected draft." if getattr(exc,"reason",None) == "protected_draft"
                               else "Composer text could not be verified.") + " Nothing sent. Request ID: req_" + uid
                elif code == "option_missing":
                    message = "Model or thinking menu step unavailable. Request ID: req_" + uid
                error = Problem(code,message,status=STATUS.get(code,502))
            else:
                error = Problem("server_error","Internal request failure.",status=500)
            request[OUTCOME] = error.body["error"]["code"]
            reply = web.json_response(error.body,status=error.status,headers=headers)
        finally:
            status = reply.status if reply is not None else 499
            endpoint = {"/v1/chat/completions":"chat","/v1/responses":"responses",
                        "/v1/models":"models"}.get(request.path,"other")
            trace("api.request",uid,status=status,endpoint=endpoint,
                  outcome=request.get(OUTCOME,"cancelled" if status==499 else "ok"),
                  body_bytes=request.content_length,elapsed_ms=int(1000*(monotonic()-start)))
        return reply

    app = web.Application(client_max_size=256*1024)
    app.router.add_route("*","/{path:.*}",handle)
    return app


@asynccontextmanager
async def api_listener(connections):
    if not connections.registry:
        yield
        return
    runner = web.AppRunner(create_api(connections),access_log=None,handler_cancellation=True,
                           auto_decompress=False,shutdown_timeout=8)
    await runner.setup()
    try:
        await web.TCPSite(runner,"0.0.0.0",8766).start()
        yield
    finally:
        await runner.cleanup()
