"""Spoon2's authenticated WebSocket peer and read-only diagnostics API."""

import asyncio
from dataclasses import dataclass, field
import hmac
from http import HTTPStatus
import json
import logging
import os
import re
import secrets
import signal
from uuid import UUID

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from device_admin import ADMIN_PATH, manage_device
from device_registry import DeviceRegistry
from device_presence import Device, record_presence
from trace_log import timestamp
from panel import DEVICES_PATH, PANEL_PATH, devices_response, panel_response, validate_panel_key

PREFIX = "/spoon2"
PROOF = re.compile(r"[0-9a-f]{64}")
EXTENSION_ORIGIN = re.compile(r"chrome-extension://[a-p]{32}")
MAX_SESSIONS = 128


def credential(name):
    value = os.environ.get(name, "")
    if len(value.encode()) < 32 or not value.isascii():
        raise SystemExit(f"{name} must contain at least 32 ASCII characters")
    return value


def session_id(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


def message(raw):
    if not isinstance(raw, str):
        raise ValueError("Text frames required")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Object required")
    return data


@dataclass(eq=False)
class NativeBrowser:
    socket: ServerConnection
    device: Device = field(default_factory=lambda: Device("windows_bridge"))
    operator_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


@dataclass(eq=False)
class Peer:
    socket: ServerConnection
    device: Device = field(default_factory=lambda: Device("chrome_extension"))
    sessions: dict = field(default_factory=dict)
    pending: dict = field(default_factory=dict)
    can_open_tabs: bool = False

    async def send(self, **data):
        await self.socket.send(json.dumps(data, separators=(",", ":"), allow_nan=False))

    async def command(self, session, method):
        if session not in self.sessions:
            raise LookupError("session unavailable")
        reply = await self.exchange(type="command", sessionId=session, method=method)
        if "error" in reply or not isinstance(reply.get("result"), dict):
            raise ValueError("diagnostics request failed")
        return reply["result"]

    async def exchange(self, **payload):
        request_id = secrets.token_hex(16)
        reply = asyncio.get_running_loop().create_future()
        self.pending[request_id] = reply
        try:
            async with asyncio.timeout(4):
                await self.send(id=request_id, **payload)
                return await reply
        finally:
            self.pending.pop(request_id, None)

    def receive(self, data):
        kind = data.get("type")
        session = data.get("sessionId")
        if kind == "session.opened" and session_id(session):
            if len(self.sessions) < MAX_SESSIONS:
                self.sessions.setdefault(session, asyncio.Lock())
        elif kind == "session.closed" and session_id(session):
            self.sessions.pop(session, None)
        elif kind == "capabilities":
            self.can_open_tabs = data.get("openTab") is True
        elif kind == "response" and isinstance(data.get("id"), str):
            reply = self.pending.get(data["id"])
            if reply and not reply.done():
                reply.set_result(data)


class Bridge:
    def __init__(self):
        self.shared_secret = credential("SPOON2_SECRET")
        self.operator_key = credential("SPOON2_OPERATOR_KEY")
        if self.shared_secret == self.operator_key:
            raise SystemExit("Use distinct extension and operator keys")
        self.panel_key = validate_panel_key(
            os.environ.get("SPOON2_PANEL_KEY", ""), self.shared_secret, self.operator_key)
        self.admin_key = validate_panel_key(
            os.environ.get("SPOON2_DEVICE_ADMIN_KEY", ""), self.shared_secret, self.operator_key)
        if self.admin_key and self.admin_key == self.panel_key:
            raise SystemExit("Use distinct panel and device admin keys")
        self.panel_origin = os.environ.get("SPOON2_PANEL_ORIGIN", "")
        self.registry = DeviceRegistry(os.environ.get("SPOON2_DEVICE_DB", "/data/devices.sqlite"),
                                       self.shared_secret) if self.admin_key else None
        self.admin_slots = asyncio.Semaphore(8)
        origin = os.environ.get("SPOON2_EXTENSION_ORIGIN")
        if origin and not EXTENSION_ORIGIN.fullmatch(origin):
            raise SystemExit("SPOON2_EXTENSION_ORIGIN must be a Chrome extension origin")
        self.allowed_origin = re.compile(re.escape(origin)) if origin else EXTENSION_ORIGIN
        self.peers = set()
        self.native_browsers = set()
        self.socket_slots = asyncio.Semaphore(16)
        self.native_slots = asyncio.Semaphore(8)

    @staticmethod
    def reply(connection, status, **body):
        response = connection.respond(status, json.dumps(body) + "\n")
        del response.headers["Content-Type"]
        response.headers["Content-Type"] = "application/json"
        response.headers["Cache-Control"] = "no-store"
        return response

    def authorized(self, headers):
        entries = headers.get_all("Authorization")
        return len(entries) == 1 and hmac.compare_digest(
            entries[0].encode(), ("Bearer " + self.operator_key).encode())

    def connected_devices(self):
        devices = [peer.device for peer in (*self.native_browsers, *self.peers)]
        devices.sort(key=lambda device: (device.connected_at, device.id))
        return self.registry.snapshots(devices) if self.registry else [device.snapshot() for device in devices]

    async def request(self, connection, request):
        path = request.path
        if path == DEVICES_PATH:
            return devices_response(connection, request.headers, self.panel_key,
                                    self.admin_key, self.connected_devices, self.reply)
        if path == ADMIN_PATH:
            if not self.registry or not self.panel_origin:
                return self.reply(connection, HTTPStatus.SERVICE_UNAVAILABLE, error="enrollment_disabled")
            if request.headers.get_all("Origin") != [self.panel_origin]:
                return self.reply(connection, HTTPStatus.FORBIDDEN, error="origin_denied")
            return None
        if path == PANEL_PATH.rstrip("/") or path.startswith(PANEL_PATH):
            return panel_response(connection, path)
        if path == PREFIX + "/native/ws":
            if request.headers.get_all("Origin"):
                return self.reply(connection, HTTPStatus.FORBIDDEN, error="origin_denied")
            return None
        if path == PREFIX + "/cdp/ws":
            if request.headers.get_all("Origin") or not self.authorized(request.headers):
                return self.reply(connection, HTTPStatus.UNAUTHORIZED, error="unauthorized")
            if len(self.native_browsers) != 1:
                return self.reply(connection, HTTPStatus.SERVICE_UNAVAILABLE,
                                  error="browser_unavailable")
            return None
        if path == PREFIX + "/ws":
            origins = request.headers.get_all("Origin")
            if len(origins) != 1 or not self.allowed_origin.fullmatch(origins[0]):
                return self.reply(connection, HTTPStatus.FORBIDDEN, error="origin_denied")
            return None
        if path == PREFIX + "/manage":
            if request.headers.get_all("Origin") or not self.authorized(request.headers):
                return self.reply(connection, HTTPStatus.UNAUTHORIZED, error="unauthorized")
            return None
        if path == PREFIX + "/healthz":
            return self.reply(connection, HTTPStatus.OK, ok=True)
        metrics_prefix = PREFIX + "/api/metrics/"
        if path != PREFIX + "/api/sessions" and not path.startswith(metrics_prefix):
            return self.reply(connection, HTTPStatus.NOT_FOUND, error="not_found")
        if not self.authorized(request.headers):
            return self.reply(connection, HTTPStatus.UNAUTHORIZED, error="unauthorized")

        if path == PREFIX + "/api/sessions":
            return self.reply(connection, HTTPStatus.OK, connections=len(self.peers),
                              sessions=[session for peer in self.peers for session in peer.sessions])

        session = path.removeprefix(metrics_prefix)
        for peer in self.peers:
            lock = peer.sessions.get(session)
            if lock is not None:
                break
        else:
            return self.reply(connection, HTTPStatus.NOT_FOUND, error="session_unavailable")

        if lock.locked():
            return self.reply(connection, HTTPStatus.CONFLICT, error="session_busy")
        try:
            async with lock:
                await peer.command(session, "Performance.enable")
                try:
                    result = await peer.command(session, "Performance.getMetrics")
                finally:
                    if session in peer.sessions:
                        await peer.command(session, "Performance.disable")
        except (ConnectionClosed, LookupError, TimeoutError, ValueError):
            return self.reply(connection, HTTPStatus.BAD_GATEWAY, error="diagnostics_unavailable")
        return self.reply(connection, HTTPStatus.OK, sessionId=session, metrics=result.get("metrics", []))

    async def websocket(self, socket):
        if socket.request.path == ADMIN_PATH:
            if self.admin_slots.locked():
                await socket.close(1013, "Server busy")
                return
            async with self.admin_slots:
                await manage_device(socket, self.admin_key, self.registry)
            return
        if socket.request.path == PREFIX + "/native/ws":
            await self.native_browser(socket)
            return
        if socket.request.path == PREFIX + "/cdp/ws":
            await self.cdp(socket)
            return
        if socket.request.path == PREFIX + "/manage":
            await self.manage(socket)
            return
        await self.extension(socket)

    async def native_browser(self, socket):
        if self.native_slots.locked():
            await socket.close(1013, "Server busy")
            return
        async with self.native_slots:
            nonce = secrets.token_hex(32)
            try:
                await socket.send(json.dumps({
                    "type": "auth.challenge", "version": 1, "nonce": nonce,
                }))
                async with asyncio.timeout(7):
                    response = message(await socket.recv())
                proof = response.get("proof")
                identifier = response.get("device_id")
                key = self.shared_secret if "device_id" not in response else (
                    self.registry.secret(identifier) if self.registry else None)
                expected = hmac.digest(
                    (key or self.shared_secret).encode(),
                    ("spoon2.v1:" + nonce).encode(),
                    "sha256",
                ).hex()
                if not key or response.get("type") != "auth.response" or not isinstance(proof, str) \
                        or not PROOF.fullmatch(proof) or not hmac.compare_digest(proof, expected):
                    await socket.send(json.dumps({"type": "auth.error"}))
                    await socket.close(1008, "Authentication failed")
                    return
                browser = NativeBrowser(socket)
                if identifier:
                    if any(peer.device.id == identifier for peer in self.native_browsers):
                        await socket.close(1008, "Device already connected")
                        return
                    browser.device.id = identifier
                    self.registry.seen(identifier, browser.device.last_seen)
                self.native_browsers.add(browser)
                await socket.send(json.dumps({"type": "auth.ok"}))
                record_presence(browser.device, "device.connected")
                await self.native_heartbeat(browser, identifier)
            except ConnectionClosed:
                pass
            except (TimeoutError, ValueError):
                await socket.close(1008, "Protocol error")
            finally:
                if "browser" in locals():
                    self.native_browsers.discard(browser)
                    record_presence(browser.device, "device.disconnected")

    async def native_heartbeat(self, browser, identifier):
        socket = browser.socket
        while True:
            try:
                await asyncio.wait_for(socket.wait_closed(), 15)
                return
            except TimeoutError:
                pass
            try:
                async with asyncio.timeout(8):
                    await (await socket.ping())
            except TimeoutError:
                record_presence(browser.device, "device.heartbeat_timeout")
                await socket.close(1011, "Heartbeat timeout")
                return
            browser.device.last_seen = timestamp()
            if identifier:
                self.registry.seen(identifier, browser.device.last_seen)

    @staticmethod
    async def relay(source, destination):
        async for payload in source:
            await destination.send(payload)

    async def cdp(self, socket):
        browsers = tuple(self.native_browsers)
        if len(browsers) != 1:
            await socket.close(1013, "Browser unavailable")
            return
        browser = browsers[0]
        if browser.operator_lock.locked():
            await socket.close(1013, "CDP client already connected")
            return
        async with browser.operator_lock:
            pumps = {
                asyncio.create_task(self.relay(socket, browser.socket)),
                asyncio.create_task(self.relay(browser.socket, socket)),
            }
            try:
                done, pending = await asyncio.wait(
                    pumps, return_when=asyncio.FIRST_COMPLETED
                )
                for task in pending:
                    task.cancel()
                await asyncio.gather(*done, *pending, return_exceptions=True)
            finally:
                await socket.close(1000, "CDP tunnel closed")

    async def manage(self, socket):
        try:
            async with asyncio.timeout(6):
                request = message(await socket.recv())
            group = request.get("group")
            if request.get("type") != "tab.open" or set(request) != {"type", "group"} or \
                    not isinstance(group, str) or not group.strip() or len(group) > 40:
                await socket.send(json.dumps({"error": {"code": "INVALID_GROUP"}}))
                return
            peers = [peer for peer in self.peers if peer.can_open_tabs]
            if len(peers) != 1:
                code = "TAB_ACTIONS_DISABLED" if not peers else "MULTIPLE_BROWSERS_ENABLED"
                await socket.send(json.dumps({"error": {"code": code}}))
                return
            try:
                reply = await peers[0].exchange(type="tab.open", group=group)
            except (TimeoutError, ConnectionClosed):
                reply = {"error": {"code": "BROWSER_UNAVAILABLE"}}
            payload = {key: reply[key] for key in ("result", "error") if key in reply}
            await socket.send(json.dumps(payload))
        except ConnectionClosed:
            pass
        except (TimeoutError, ValueError):
            await socket.close(1008, "Protocol error")

    async def extension(self, socket):
        if self.socket_slots.locked():
            await socket.close(1013, "Server busy")
            return
        async with self.socket_slots:
            await self.handle_extension(socket)

    async def handle_extension(self, socket):
        peer = Peer(socket)
        nonce = secrets.token_hex(32)
        try:
            await peer.send(type="auth.challenge", version=1, nonce=nonce)
            async with asyncio.timeout(7):
                response = message(await socket.recv())
            proof = response.get("proof")
            expected = hmac.digest(self.shared_secret.encode(), ("spoon2.v1:" + nonce).encode(), "sha256").hex()
            if response.get("type") != "auth.response" or not isinstance(proof, str) \
                    or not PROOF.fullmatch(proof) or not hmac.compare_digest(proof, expected):
                await peer.send(type="auth.error")
                await socket.close(1008, "Authentication failed")
                return

            self.peers.add(peer)
            record_presence(peer.device, "device.connected")
            await peer.send(type="auth.ok")
            while True:
                async with asyncio.timeout(55):
                    data = message(await socket.recv())
                if data.get("type") == "ping":
                    peer.device.last_seen = timestamp()
                    await peer.send(type="pong")
                else:
                    peer.receive(data)
        except ConnectionClosed:
            pass
        except (TimeoutError, ValueError):
            await socket.close(1008, "Protocol error")
        finally:
            if peer in self.peers:
                self.peers.remove(peer)
                record_presence(peer.device, "device.disconnected")
            peer.sessions.clear()
            for future in peer.pending.values():
                if not future.done():
                    future.set_result({"error": "connection_ended"})


async def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("websockets.server").setLevel(logging.WARNING)
    bridge = Bridge()
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, stopped.set)
    async with serve(bridge.websocket, "0.0.0.0", 8765, process_request=bridge.request,
                     max_size=64 * 1024 * 1024, max_queue=4,
                     compression=None, open_timeout=15, close_timeout=3):
        print("Spoon2 listening on port 8765", flush=True)
        await stopped.wait()


if __name__ == "__main__":
    asyncio.run(main())
