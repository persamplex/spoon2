"""Dispatch Spoon2 HTTP requests and WebSocket handshakes."""

import asyncio
from http import HTTPStatus
import json

from websockets.exceptions import ConnectionClosed

from device_admin import ADMIN_PATH, manage_device
from panel_session import PanelSessions
from trace_log import trace, trace_id
from panel import DEVICES_PATH, PANEL_PATH, bearer_matches, devices_response, panel_response

PREFIX = "/spoon2"
PANEL_SESSION_PATH = PREFIX + "/api/panel-session"


def json_reply(connection, status, **body):
    response = connection.respond(status, json.dumps(body) + "\n")
    del response.headers["Content-Type"]
    response.headers["Content-Type"] = "application/json"
    response.headers["Cache-Control"] = "no-store"
    return response


def same_panel_origin(headers):
    # Nginx overwrites the forwarded scheme; the backend listens on loopback.
    hosts = headers.get_all("Host")
    if len(hosts) != 1 or headers.get_all("X-Forwarded-Proto") != ["https"]:
        return False
    authority = hosts[0].lower().removesuffix(":443")
    return bool(authority) and headers.get_all("Origin") == [f"https://{authority}"]


class Router:
    def __init__(self, settings, connections):
        self.settings = settings
        self.connections = connections
        self.panel_sessions = PanelSessions()
        self.routes = {
            ADMIN_PATH: (self.enrollment, asyncio.Semaphore(8)),
            PREFIX + "/native/ws": (connections.native_browser, asyncio.Semaphore(8)),
            PREFIX + "/ws": (connections.extension, asyncio.Semaphore(16)),
            PREFIX + "/cdp/ws": (connections.cdp, None),
            PREFIX + "/manage": (connections.manage, None),
        }

    async def enrollment(self, socket):
        await manage_device(socket, self.connections.registry, self.connections.delete_device,
                            self.connections.native_browsers)

    def panel_session(self, connection, headers):
        action = headers.get_all("X-Spoon2-Session")
        if action == ["close"]:
            response = json_reply(connection, HTTPStatus.OK, ok=True)
            response.headers["Set-Cookie"] = self.panel_sessions.end(headers)
            return response
        if action != ["open"]:
            return json_reply(connection, HTTPStatus.BAD_REQUEST, error="invalid_action")
        if not self.settings.panel_password:
            return json_reply(connection, HTTPStatus.SERVICE_UNAVAILABLE, error="panel_disabled")
        authorized = bearer_matches(headers, self.settings.panel_password)
        trace("panel.login", trace_id(), outcome="ok" if authorized else "denied")
        if not authorized:
            return json_reply(connection, HTTPStatus.UNAUTHORIZED, error="unauthorized")
        response = json_reply(connection, HTTPStatus.OK, ok=True)
        response.headers["Set-Cookie"] = self.panel_sessions.start()
        return response

    async def request(self, connection, request):
        path = request.path
        if path == PANEL_SESSION_PATH:
            return self.panel_session(connection, request.headers)
        if path == DEVICES_PATH:
            return devices_response(connection, self.settings.panel_password,
                                    self.panel_sessions.active(request.headers),
                                    self.connections.connected_devices, json_reply)
        if path == ADMIN_PATH:
            if not self.connections.registry:
                return json_reply(connection, HTTPStatus.SERVICE_UNAVAILABLE, error="enrollment_disabled")
            if not same_panel_origin(request.headers):
                return json_reply(connection, HTTPStatus.FORBIDDEN, error="origin_denied")
            if not self.panel_sessions.active(request.headers):
                return json_reply(connection, HTTPStatus.UNAUTHORIZED, error="unauthorized")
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
