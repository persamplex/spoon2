"""One authenticated device management action per WebSocket."""

import asyncio
import json

from websockets.exceptions import ConnectionClosed

from api.catalog import ADMIN, administer
from api.service import playground
from ai_detection import detect
from site_rules import RuleHit
from site_logs import activity, recent
from site_choices import manage_choices, CHOICE_ACTIONS
from sites import learn_site_flow, manage_sites, site_browser_action, site_flow
from trace_log import trace, trace_id

ADMIN_PATH = "/spoon2/devices/ws"


async def learn_until_closed(socket, learner):
    task = asyncio.create_task(learner)
    closed = asyncio.create_task(socket.wait_closed())
    try:
        done, _ = await asyncio.wait((task, closed), return_when=asyncio.FIRST_COMPLETED)
        if closed in done:
            return
        result = task.result()
        await socket.send(json.dumps(result))
        return result
    finally:
        for pending in (task, closed):
            pending.cancel()
        await asyncio.gather(task, closed, return_exceptions=True)


async def manage_device(socket, registry, delete_device, browsers=()):
    identifier = trace_id()
    data = {}
    event = "device.admin"
    outcome = "invalid_request"
    try:
        async with asyncio.timeout(5):
            raw = await socket.recv()
        if not isinstance(raw, str) or len(raw) > 200 * 1024:
            raise ValueError("invalid_request")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("invalid_request")
        action = data.get("action")
        if len(raw) > 2304 and action not in CHOICE_ACTIONS and action not in ("api-playground", "rule-order", "error-save", "rule-save", "rule-test", "site-action-save", "site-action-check", "site-flow-verify"):
            raise ValueError("invalid_request")
        if action == "site-ai-detect":
            event = action

            async def progress(stage):
                await socket.send(json.dumps({"progress": stage}))

            result = await learn_until_closed(socket, detect(registry, browsers, data, identifier, progress))
            outcome = "ok" if result else "cancelled"
            return
        if action == "api-playground":
            event = action
            result = await learn_until_closed(socket, playground(socket,registry,browsers,data,identifier))
            outcome = result.get("error","ok") if result else "cancelled"
            return
        if action in ADMIN:
            event = action
            await socket.send(json.dumps(administer(registry, data)))
            outcome = "ok"
            return
        if action == "site-logs":
            event = action
            await socket.send(json.dumps(recent(registry, data)))
            outcome = "ok"
            return
        if action in CHOICE_ACTIONS:
            event = action

            async def menu_ready():
                await socket.send(json.dumps({"progress": "menu_ready"}))

            result = await learn_until_closed(socket, manage_choices(registry, browsers, data, menu_ready))
            outcome = "ok" if result else "cancelled"
            return
        if action == "site-action-check":
            event = action
            await socket.send(json.dumps(await site_browser_action(registry, browsers, data, check=True)))
            outcome = "ok"
            return
        if action == "site-flow-learn":
            event = action
            async def ready(stage="auto_detect_ready"):
                await socket.send(json.dumps({"progress": stage}))

            result = await learn_until_closed(socket, learn_site_flow(registry, browsers, data, ready))
            if result is None:
                outcome = "cancelled"
            else:
                missing = [k for k in ("input-box", "send-button", "answer-box") if k not in result["selectors"]]
                outcome = "missing_" + "_".join(missing) if missing else "ok"
            return
        if action in ("site-flow-get", "site-flow-verify"):
            event = action
            await socket.send(json.dumps(await site_flow(registry, browsers, data)))
            outcome = "ok"
            return
        if action in ("rule-order", "rule-system-save", "error-save", "error-delete", "rule-list", "rule-save", "rule-delete", "rule-test", "site-list", "site-test", "site-save", "site-action-get", "site-action-save"):
            event = action
            response = await manage_sites(registry, browsers, data)
            await socket.send(json.dumps(response))
            outcome = "ok"
            return
        if action not in ("add", "reveal", "delete"):
            raise ValueError("invalid_request")
        event = "device." + action
        device_id = registry.add(data.get("name")) if action == "add" else data.get("id")
        if action == "delete":
            await delete_device(device_id)
            response = {"id": device_id, "deleted": True}
        else:
            secret = registry.secret(device_id)
            if secret is None:
                raise ValueError("unknown_device")
            response = {"id": device_id, "secret": secret}
        await socket.send(json.dumps(response))
        outcome = "ok"
    except (TimeoutError, ConnectionClosed):
        outcome = "disconnected"
    except RuleHit as error:
        outcome = "site_rule_" + error.details["outcome"]
        await socket.send(json.dumps({"error": "site_rule", "rule": error.details}))
    except ValueError as error:
        outcome = error.args[0] if type(error) is ValueError else "invalid_request"
        await socket.send(json.dumps({"error": outcome}))
    finally:
        activity(registry, data, event, outcome, identifier)
        trace(event, identifier, outcome=outcome)
