"""Check the deployed Spoon2 routes with an isolated protocol fixture."""

import argparse
import asyncio
import hmac
from http.client import HTTPException
import json
import os
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus


async def get(base, path, key=None):
    def request():
        headers = {"Authorization": "Bearer " + key} if key else {}
        try:
            with urlopen(Request(base + path, headers=headers), timeout=15) as result:
                return result.status, json.load(result)
        except HTTPError as error:
            return error.code, json.load(error)
        except HTTPException as error:
            raise RuntimeError(f"HTTP request failed on {path}") from error

    return await asyncio.to_thread(request)


async def receive(socket):
    return json.loads(await asyncio.wait_for(socket.recv(), 6))


async def send(socket, **data):
    await socket.send(json.dumps(data))


async def authenticate(socket, secret):
    challenge = await receive(socket)
    assert challenge["type"] == "auth.challenge" and challenge["version"] == 1
    proof = hmac.digest(secret.encode(), ("spoon2.v1:" + challenge["nonce"]).encode(), "sha256").hex()
    await send(socket, type="auth.response", proof=proof)
    return (await receive(socket))["type"]


async def run(base):
    secret = os.environ["SPOON2_SECRET"]
    operator = os.environ["SPOON2_OPERATOR_KEY"]
    origin = os.environ.get("SPOON2_EXTENSION_ORIGIN", "chrome-extension://" + "a" * 32)
    ws = base.replace("https://", "wss://", 1) if base.startswith("https://") else base.replace("http://", "ws://", 1)
    ws += "/ws"
    assert await get(base, "/healthz") == (200, {"ok": True})
    assert (await get(base, "/api/sessions"))[0] == 401
    try:
        async with connect(ws, origin="https://example.invalid", proxy=None):
            raise AssertionError("Unexpected origin accepted")
    except InvalidStatus as error:
        assert error.response.status_code == 403
    async with connect(ws, origin=origin, proxy=None) as socket:
        assert await authenticate(socket, "wrong-test-secret") == "auth.error"
    async with connect(ws, origin=origin, proxy=None) as socket:
        assert await authenticate(socket, secret) == "auth.ok"
        await send(socket, type="ping")
        assert await receive(socket) == {"type": "pong"}
        session = str(uuid4())
        await send(socket, type="session.opened", sessionId=session)
        await send(socket, type="ping")
        assert await receive(socket) == {"type": "pong"}
        status, listing = await get(base, "/api/sessions", operator)
        assert status == 200 and session in listing["sessions"]
        metric = {"name": "Nodes", "value": 12}
        task = asyncio.create_task(get(base, "/api/metrics/" + session, operator))
        for method in ("Performance.enable", "Performance.getMetrics", "Performance.disable"):
            request = await receive(socket)
            assert request["type"] == "command" and request["sessionId"] == session and request["method"] == method
            result = {"metrics": [metric]} if method == "Performance.getMetrics" else {}
            await send(socket, type="response", id=request["id"], result=result)
        assert await task == (200, {"sessionId": session, "metrics": [metric]})
        await send(socket, type="session.closed", sessionId=session)
        await send(socket, type="ping")
        assert await receive(socket) == {"type": "pong"}
        assert (await get(base, "/api/metrics/" + session, operator))[0] == 404
    print("PASS health, origin, wrong and correct secret, heartbeat, operator API, metrics and detach")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", help="e.g. https://YOUR_DOMAIN/spoon2")
    asyncio.run(run(parser.parse_args().base.rstrip("/")))
