"""Manage authenticated peers, heartbeats, and WebSocket relays."""

import asyncio
from dataclasses import dataclass, field
import hmac
import json
import re
import secrets
from uuid import UUID

from api.parallel import ApiPool
from api.page_pool import supervise
from browser_tabs import retire_idle_tab, restore_tabs
from device_registry import DeviceRegistry
from sites import site_browser_action
from site_rules import RuleHit

from websockets.asyncio.server import ServerConnection
from websockets.exceptions import ConnectionClosed

from device_presence import Device, record_presence
from site_logs import activity
from trace_log import timestamp, trace_id

PROOF = re.compile(r"[0-9a-f]{64}")
MAX_SESSIONS = 128
HEARTBEAT_INTERVAL = 15
HEARTBEAT_TIMEOUT = 8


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


async def receive_message(socket, timeout):
    async with asyncio.timeout(timeout):
        return message(await socket.recv())


@dataclass(eq=False)
class NativeBrowser:
    socket: ServerConnection
    device: Device = field(default_factory=lambda: Device("windows_bridge"))
    operator_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    action_tabs: dict[str, str] = field(default_factory=dict)
    pending_replies: dict[str, tuple] = field(default_factory=dict)
    recovery_until: dict[str, float] = field(default_factory=dict)
    owned_tabs: dict[str, float] = field(default_factory=dict)
    api_pool: ApiPool = field(default_factory=ApiPool)
    conversations: dict = field(default_factory=dict)
    idle_pages: dict = field(default_factory=dict)
    completed_inputs: dict = field(default_factory=dict)
    api_used: dict = field(default_factory=dict)
    registry: DeviceRegistry | None = None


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

    async def metrics(self, session, lock):
        async with lock:
            await self.command(session, "Performance.enable")
            try:
                result = await self.command(session, "Performance.getMetrics")
            finally:
                if session in self.sessions:
                    await self.command(session, "Performance.disable")
        return result.get("metrics", [])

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


class Connections:
    def __init__(self, shared_secret, registry):
        self.shared_secret = shared_secret
        self.registry = registry
        self.peers = set()
        self.native_browsers = set()

    def session_owner(self, session):
        for peer in self.peers:
            if lock := peer.sessions.get(session):
                return peer, lock
        return None

    def connected_devices(self):
        devices = [peer.device for peer in (*self.native_browsers, *self.peers)]
        devices.sort(key=lambda device: (device.connected_at, device.id))
        return self.registry.snapshots(devices) if self.registry else [device.snapshot() for device in devices]

    async def authenticate(self, socket, enrolled=False):
        nonce = secrets.token_hex(32)
        await socket.send(json.dumps(dict(type="auth.challenge", version=1, nonce=nonce)))
        response = await receive_message(socket, 7)
        key = self.shared_secret
        if enrolled and "device_id" in response:
            key = self.registry.secret(response["device_id"]) if self.registry else None
        proof = response.get("proof")
        expected = hmac.digest((key or self.shared_secret).encode(),
                               ("spoon2.v1:" + nonce).encode(), "sha256").hex()
        if (key and response.get("type") == "auth.response" and isinstance(proof, str)
                and PROOF.fullmatch(proof) and hmac.compare_digest(proof, expected)):
            return response
        await socket.send(json.dumps({"type": "auth.error"}))
        await socket.close(1008, "Authentication failed")
        return None

    async def native_browser(self, socket):
        response = await self.authenticate(socket, enrolled=True)
        if response is None:
            return
        identifier = response.get("device_id")
        browser = NativeBrowser(socket)
        if identifier:
            if any(peer.device.id == identifier for peer in self.native_browsers):
                await socket.close(1008, "Device already connected")
                return
            browser.device.id = identifier
            restore_tabs(browser, self.registry)
            self.registry.seen(identifier, browser.device.last_seen)
        self.native_browsers.add(browser)
        record_presence(browser.device, "device.connected")
        try:
            await socket.send(json.dumps({"type": "auth.ok"}))
            worker = asyncio.create_task(supervise(browser)) if identifier else None
            try:
                await self.native_heartbeat(browser, identifier)
            finally:
                if worker:
                    worker.cancel()
                    await asyncio.gather(worker,return_exceptions=True)
        finally:
            self.native_browsers.discard(browser)
            record_presence(browser.device, "device.disconnected")

    async def delete_device(self, identifier):
        if not self.registry.delete(identifier):
            raise ValueError("unknown_device")
        browser = next((peer for peer in self.native_browsers if peer.device.id == identifier), None)
        if browser:
            self.native_browsers.discard(browser)
            await browser.socket.close(1008, "Device registration deleted")

    async def native_heartbeat(self, browser, identifier):
        socket = browser.socket
        while True:
            try:
                await asyncio.wait_for(socket.wait_closed(), HEARTBEAT_INTERVAL)
                return
            except TimeoutError:
                pass
            try:
                async with asyncio.timeout(HEARTBEAT_TIMEOUT):
                    await (await socket.ping())
            except TimeoutError:
                record_presence(browser.device, "device.heartbeat_timeout")
                await socket.close(1011, "Heartbeat timeout")
                return
            browser.device.last_seen = timestamp()
            if identifier:
                self.registry.seen(identifier, browser.device.last_seen)
            await retire_idle_tab(browser)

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
        request = await receive_message(socket, 6)
        if request.get("type") == "site.action":
            try:
                result = await site_browser_action(self.registry, self.native_browsers, request, check=False)
                response = {"result": result}
                outcome = "ok"
            except RuleHit as error:
                response = {"error": error.details}
                outcome = "site_rule_" + error.details["outcome"]
            except ValueError as error:
                response = {"error": {"code": str(error)}}
                outcome = str(error)
            activity(self.registry, request, "api-action", outcome, trace_id())
            await socket.send(json.dumps(response))
            return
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

    async def extension(self, socket):
        if await self.authenticate(socket) is None:
            return
        peer = Peer(socket)
        self.peers.add(peer)
        record_presence(peer.device, "device.connected")
        try:
            await peer.send(type="auth.ok")
            while True:
                data = await receive_message(socket, 55)
                if data.get("type") == "ping":
                    peer.device.last_seen = timestamp()
                    await peer.send(type="pong")
                else:
                    peer.receive(data)
        finally:
            self.peers.remove(peer)
            record_presence(peer.device, "device.disconnected")
            peer.sessions.clear()
            for future in peer.pending.values():
                if not future.done():
                    future.set_result({"error": "connection_ended"})
