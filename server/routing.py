"""Dispatch Spoon2 HTTP requests and WebSocket handshakes."""

import asyncio
from http import HTTPStatus
import json

from websockets.exceptions import ConnectionClosed

from device_admin import ADMIN_PATH, manage_device
from panel import DEVICES_PATH, PANEL_PATH, bearer_matches, devices_response, panel_response

PREFIX = "/spoon2"


def json_reply(connection, status, **body):
    response = connection.respond(status, json.dumps(body) + "\n")
    del response.headers["Content-Type"]
    response.headers["Content-Type"] = "application/json"
    response.headers["Cache-Control"] = "no-store"
    return response


class Router:
    def __init__(self, settings, connections):
        self.settings = settings
        self.connections = connections
        self.routes = {
            ADMIN_PATH: (self.enrollment, asyncio.Semaphore(8)),
            PREFIX + "/native/ws": (connections.native_browser, asyncio.Semaphore(8)),
            PREFIX + "/ws": (connections.extension, asyncio.Semaphore(16)),
            PREFIX + "/cdp/ws": (connections.cdp, None),
            PREFIX + "/manage": (connections.manage, None),
        }

    async def enrollment(self, socket):
        await manage_device(socket, self.settings.admin_key, self.connections.registry)

    async def request(self, connection, request):
        path = request.path
        if path == DEVICES_PATH:
            return devices_response(connection, request.headers, self.settings.panel_key,
                                    self.settings.admin_key, self.connections.connected_devices, json_reply)
        if path == ADMIN_PATH:
            if not self.connections.registry or not self.settings.panel_origin:
                return json_reply(connection, HTTPStatus.SERVICE_UNAVAILABLE, error="enrollment_disabled")
            if request.headers.get_all("Origin") != [self.settings.panel_origin]:
                return json_reply(connection, HTTPStatus.FORBIDDEN, error="origin_denied")
            return None
        if path == PANEL_PATH.rstrip("/") or path.startswith(PANEL_PATH):
            return panel_response(connection, path)
        if path == PREFIX + "/native/ws":
            if request.headers.get_all("Origin"):
                return json_reply(connection, HTTPStatus.FORBIDDEN, error="origin_denied")
            return None
        if path in (PREFIX + "/cdp/ws", PREFIX + "/manage"):
            if request.headers.get_all("Origin") or not bearer_matches(request.headers, self.settings.operator_key):
                return json_reply(connection, HTTPStatus.UNAUTHORIZED, error="unauthorized")
            if path.endswith("/cdp/ws") and len(self.connections.native_browsers) != 1:
                return json_reply(connection, HTTPStatus.SERVICE_UNAVAILABLE, error="browser_unavailable")
            return None
        if path == PREFIX + "/ws":
            origins = request.headers.get_all("Origin")
            if len(origins) != 1 or not self.settings.allowed_origin.fullmatch(origins[0]):
                return json_reply(connection, HTTPStatus.FORBIDDEN, error="origin_denied")
            return None
        if path == PREFIX + "/healthz":
            return json_reply(connection, HTTPStatus.OK, ok=True)
        metrics_prefix = PREFIX + "/api/metrics/"
        if path != PREFIX + "/api/sessions" and not path.startswith(metrics_prefix):
            return json_reply(connection, HTTPStatus.NOT_FOUND, error="not_found")
        if not bearer_matches(request.headers, self.settings.operator_key):
            return json_reply(connection, HTTPStatus.UNAUTHORIZED, error="unauthorized")

        if path == PREFIX + "/api/sessions":
            return json_reply(connection, HTTPStatus.OK, connections=len(self.connections.peers),
                              sessions=[session for peer in self.connections.peers for session in peer.sessions])

        session = path.removeprefix(metrics_prefix)
        owner = self.connections.session_owner(session)
        if owner is None:
            return json_reply(connection, HTTPStatus.NOT_FOUND, error="session_unavailable")
        peer, lock = owner
        if lock.locked():
            return json_reply(connection, HTTPStatus.CONFLICT, error="session_busy")
        try:
            metrics = await peer.metrics(session, lock)
        except (ConnectionClosed, LookupError, TimeoutError, ValueError):
            return json_reply(connection, HTTPStatus.BAD_GATEWAY, error="diagnostics_unavailable")
        return json_reply(connection, HTTPStatus.OK, sessionId=session, metrics=metrics)

    async def websocket(self, socket):
        handler, slots = self.routes[socket.request.path]
        try:
            if slots is None:
                await handler(socket)
            elif slots.locked():
                await socket.close(1013, "Server busy")
            else:
                async with slots:
                    await handler(socket)
        except ConnectionClosed:
            pass
        except (TimeoutError, ValueError):
            await socket.close(1008, "Protocol error")
