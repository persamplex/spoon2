"""One authenticated enrollment or key reveal per WebSocket."""

import asyncio
import hmac
import json

from websockets.exceptions import ConnectionClosed

from trace_log import trace, trace_id

ADMIN_PATH = "/spoon2/devices/ws"


async def manage_device(socket, admin_key, registry):
    identifier = trace_id()
    event = "device.admin"
    outcome = "invalid_request"
    try:
        async with asyncio.timeout(5):
            raw = await socket.recv()
        if not isinstance(raw, str) or len(raw) > 1024:
            raise ValueError("invalid_request")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("invalid_request")
        key = data.get("key")
        if not isinstance(key, str) or not hmac.compare_digest(admin_key.encode(), key.encode()):
            raise ValueError("unauthorized")
        action = data.get("action")
        if action == "add":
            device_id = registry.add(data.get("name"))
        elif action == "reveal":
            device_id = data.get("id")
        else:
            raise ValueError("invalid_request")
        event = "device." + action
        secret = registry.secret(device_id)
        if secret is None:
            raise ValueError("unknown_device")
        await socket.send(json.dumps({"id": device_id, "secret": secret}))
        outcome = "ok"
    except (TimeoutError, ConnectionClosed):
        outcome = "disconnected"
    except ValueError as error:
        outcome = error.args[0] if type(error) is ValueError else "invalid_request"
        await socket.send(json.dumps({"error": outcome}))
    finally:
        trace(event, identifier, outcome=outcome)
