"""Exercise the unpacked extension against real Chromium CDP and a fixture WSS peer."""

import argparse
import asyncio
import base64
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import shutil
import ssl
import subprocess
import tempfile
from threading import Thread
from urllib.request import urlopen

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

ROOT = Path(__file__).resolve().parents[1]
SECRET = "spoon2-fixture-secret"
TIMEOUT = 8


class FixturePage(BaseHTTPRequestHandler):
    def do_GET(self):
        content = b'<button onclick="console.timeStamp(\'fixture-private-label\')">Mark</button>'
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *_):
        pass


class Browser:
    def __init__(self, process, profile):
        self.process = process
        self.profile = profile

    async def open(self):
        port_file = self.profile / "DevToolsActivePort"
        for _ in range(100):
            if port_file.exists():
                port, path = port_file.read_text().splitlines()
                self.http = f"http://127.0.0.1:{port}"
                self.socket = await connect(f"ws://127.0.0.1:{port}{path}", proxy=None)
                return
            if self.process.poll() is not None:
                raise RuntimeError("Chromium exited before opening DevTools.")
            await asyncio.sleep(.1)
        raise TimeoutError("Chromium DevTools did not start.")

    async def call(self, method, params):
        await self.socket.send(json.dumps(dict(id=1, method=method, params=params)))
        while True:
            result = json.loads(await self.socket.recv())
            if result.get("id") == 1:
                assert "error" not in result, result
                return result["result"]

    async def tab(self, url):
        data = await self.call("Target.createTarget", {"url": url})
        return data["targetId"]

    async def evaluate(self, target, expression):
        with urlopen(self.http + "/json/list", timeout=TIMEOUT) as response:
            targets = json.load(response)
        address = next(item["webSocketDebuggerUrl"] for item in targets if item["id"] == target)
        async with connect(address, proxy=None) as socket:
            await socket.send(json.dumps(dict(id=1, method="Runtime.evaluate",
                params=dict(expression=expression, returnByValue=True))))
            while True:
                result = json.loads(await socket.recv())
                if result.get("id") == 1:
                    assert "error" not in result, result
                    assert "exceptionDetails" not in result["result"], result
                    return result["result"]["result"].get("value")

    async def until(self, target, expression, expected=True):
        async with asyncio.timeout(TIMEOUT):
            while await self.evaluate(target, expression) != expected:
                await asyncio.sleep(.1)


class Peer:
    def __init__(self):
        self.connections = asyncio.Queue()
        self.rejected = asyncio.Event()
        self.ping = asyncio.Event()

    async def serve(self, socket):
        nonce = secrets.token_hex(32)
        await self.send(socket, type="auth.challenge", version=1, nonce=nonce)
        response = await self.receive(socket)
        expected = hmac.new(SECRET.encode(), ("spoon2.v1:" + nonce).encode(), "sha256").hexdigest()
        if response.get("type") != "auth.response" or not hmac.compare_digest(response.get("proof", ""), expected):
            self.rejected.set()
            await self.send(socket, type="auth.error")
            await socket.close()
            return
        await self.send(socket, type="auth.ok")
        messages = asyncio.Queue()
        await self.connections.put((socket, messages))
        async for message in socket:
            data = json.loads(message)
            if data.get("type") == "ping":
                await self.send(socket, type="pong")
                self.ping.set()
            else:
                await messages.put(data)

    @staticmethod
    async def send(socket, **data):
        await socket.send(json.dumps(data))

    @staticmethod
    async def receive(socket):
        return json.loads(await asyncio.wait_for(socket.recv(), TIMEOUT))

    async def next_connection(self):
        return await asyncio.wait_for(self.connections.get(), TIMEOUT)

    @staticmethod
    async def expect(messages, message_type, **fields):
        data = await asyncio.wait_for(messages.get(), TIMEOUT)
        assert data["type"] == message_type and all(data.get(k) == v for k, v in fields.items()), data
        return data

    async def command(self, socket, request, session, method, **extra):
        await self.send(socket, type="command", id=request, sessionId=session, method=method, **extra)


def tls_fixture(directory):
    key, cert = directory / "key.pem", directory / "cert.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
                    "-keyout", key, "-out", cert], check=True, capture_output=True)
    public = subprocess.check_output(["openssl", "x509", "-in", cert, "-pubkey", "-noout"])
    der = subprocess.run(["openssl", "pkey", "-pubin", "-outform", "DER"],
                         input=public, capture_output=True, check=True).stdout
    pin = base64.b64encode(hashlib.sha256(der).digest()).decode()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    return context, pin


async def exercise(browser, peer, extension, fixture, endpoint):
    fixture_one = await browser.tab(fixture + "/one")
    fixture_two = await browser.tab(fixture + "/two")
    popup = await browser.tab(f"chrome-extension://{extension}/popup.html")
    try:
        await browser.until(popup, "document.querySelector('#toggle')?.disabled === false")
    except TimeoutError:
        print(await browser.evaluate(popup, "[location.href, document.body.innerText]"))
        print(await browser.call("Target.getTargets", {}))
        raise

    async def configure(key):
        await browser.evaluate(popup, f"""document.querySelector('#url').value = {json.dumps(endpoint)};
            document.querySelector('#secret').value = {json.dumps(key)};
            document.querySelector('#toggle').click();""")

    await configure("wrong-for-this-fixture")
    await asyncio.wait_for(peer.rejected.wait(), TIMEOUT)
    await browser.until(popup, "document.querySelector('#status').textContent", "Reconnecting")
    await browser.evaluate(popup, "document.querySelector('#toggle').click()")
    await browser.until(popup, "document.querySelector('#status').textContent", "Off")
    for target in (fixture_one, fixture_two):
        await browser.until(target, "document.readyState", "complete")
    await configure(SECRET)
    socket, messages = await peer.next_connection()
    await browser.until(popup, "document.querySelector('#status').textContent", "Connected")
    print("PASS WSS and HMAC authentication (invalid and valid secret)", flush=True)

    await peer.expect(messages, "capabilities", openTab=True)
    opened = [(await peer.expect(messages, "session.opened"))["sessionId"] for _ in range(2)]
    session_one, session_two = opened
    assert session_one != session_two
    assert await browser.evaluate(popup, "document.querySelectorAll('button').length") == 1
    await browser.until(popup, "document.querySelector('#approvedTabs').textContent", "2 web tabs connected")
    await peer.command(socket, "unapproved", "bad", "Performance.enable")
    await peer.expect(messages, "response", id="unapproved", error={"code": "SESSION_UNAVAILABLE"})
    print("PASS one on/off control enables diagnostics and grouped tabs together", flush=True)

    await peer.command(socket, "enable1", session_one, "Performance.enable")
    await peer.command(socket, "enable2", session_two, "Performance.enable")
    responses = [await peer.expect(messages, "response") for _ in range(2)]
    assert {item["id"] for item in responses} == {"enable1", "enable2"}
    assert all(item.get("result") == {} for item in responses)
    for index, session in enumerate((session_one, session_two)):
        request = f"metrics{index}"
        await peer.command(socket, request, session, "Performance.getMetrics", params={})
        data = await peer.expect(messages, "response", id=request)
        assert any(metric["name"] == "Nodes" and metric["value"] > 0
                   for metric in data["result"]["metrics"]), data

    await peer.command(socket, "denied", session_one, "Runtime.evaluate")
    await peer.expect(messages, "response", id="denied", error={"code": "METHOD_OR_PARAMS_DENIED"})
    await peer.command(socket, "params", session_one, "Page.enable", params={"unexpected": True})
    await peer.expect(messages, "response", id="params", error={"code": "METHOD_OR_PARAMS_DENIED"})
    await peer.command(socket, "page", session_one, "Page.enable")
    await peer.expect(messages, "response", id="page", result={})
    print("PASS two tabs, real CDP results, rejected commands and invalid params", flush=True)

    await browser.evaluate(fixture_one, "document.querySelector('button').click()")
    event = await peer.expect(messages, "event", method="Performance.metrics")
    session_one = event["sessionId"]
    assert session_one in opened
    session_two = next(session for session in opened if session != session_one)
    assert set(event["params"]) == {"metrics"}, event
    assert event["params"]["metrics"], event
    for method in ("Page.disable", "Performance.disable"):
        await peer.command(socket, method, session_one, method)
        await peer.expect(messages, "response", id=method, result={})
    await browser.until(fixture_one, "document.title.startsWith('🟢 ')")
    await browser.until(fixture_one, "!document.title.startsWith('🟢 ')")
    print("PASS tab title shows and clears Spoon2 activity", flush=True)

    await browser.evaluate(fixture_two, "location.href = '/new-page'")
    await peer.expect(messages, "session.closed", sessionId=session_two, reason="navigation")
    replacement_id = (await peer.expect(messages, "session.opened"))["sessionId"]
    assert replacement_id not in opened
    await peer.command(socket, "revoked", session_two, "Performance.getMetrics")
    await peer.expect(messages, "response", id="revoked", error={"code": "SESSION_UNAVAILABLE"})
    print("PASS real CDP event and navigation starts a fresh session", flush=True)

    await asyncio.wait_for(peer.ping.wait(), 23)
    fixture_three = await browser.tab(fixture + "/three")
    await browser.until(fixture_three, "document.readyState", "complete")
    old_id = (await peer.expect(messages, "session.opened"))["sessionId"]
    await socket.close()
    new_socket, new_messages = await peer.next_connection()
    await peer.expect(new_messages, "capabilities", openTab=True)
    new_ids = [(await peer.expect(new_messages, "session.opened"))["sessionId"] for _ in range(3)]
    assert len(set(new_ids)) == 3 and old_id not in new_ids
    await peer.command(new_socket, "stale", old_id, "Performance.enable")
    await peer.expect(new_messages, "response", id="stale", error={"code": "SESSION_UNAVAILABLE"})
    await peer.send(new_socket, type="tab.open", id="reject-url", group="تست", url=fixture)
    await peer.expect(new_messages, "response", id="reject-url", error={"code": "INVALID_GROUP"})
    await peer.send(new_socket, type="tab.open", id="open", group="تست")
    await peer.expect(new_messages, "response", id="open", result={"group": "تست", "reused": False})
    await asyncio.sleep(5.1)
    await peer.send(new_socket, type="tab.open", id="reuse", group="تست")
    await peer.expect(new_messages, "response", id="reuse", result={"group": "تست", "reused": True})
    targets = (await browser.call("Target.getTargets", {}))["targetInfos"]
    assert sum(t.get("url") == "about:blank" and t["type"] == "page" for t in targets) == 3, targets
    print("PASS Chrome opens blank tabs and reuses the named group after local consent", flush=True)
    await browser.evaluate(popup, "document.querySelector('#toggle').click()")
    await asyncio.wait_for(new_socket.wait_closed(), TIMEOUT)
    await browser.until(popup, "document.querySelector('#status').textContent", "Off")
    await browser.until(popup, "document.querySelector('#approvedTabs').hidden", True)
    try:
        await asyncio.wait_for(peer.connections.get(), 2)
    except TimeoutError:
        pass
    else:
        raise AssertionError("Disconnect opened another connection.")
    print("PASS 20-second heartbeat, automatic reconnect with fresh session IDs, and immediate disconnect", flush=True)


async def main(chrome, identity_only):
    with tempfile.TemporaryDirectory(prefix="spoon2-") as temp:
        directory = Path(temp)
        extension = directory / "extension"
        shutil.copytree(ROOT / "extension", extension)
        manifest = json.loads((extension / "manifest.json").read_text())
        public_key = base64.b64decode(manifest["key"], validate=True)
        digest = hashlib.sha256(public_key).hexdigest()[:32]
        extension_id = digest.translate(str.maketrans("0123456789abcdef", "abcdefghijklmnop"))
        tls, pin = tls_fixture(directory)
        peer = Peer()
        http = ThreadingHTTPServer(("127.0.0.1", 0), FixturePage)
        thread = Thread(target=http.serve_forever, daemon=True)
        thread.start()
        fixture = f"http://127.0.0.1:{http.server_port}"
        profile = directory / "profile"
        try:
            async with serve(peer.serve, "127.0.0.1", 0, ssl=tls, ping_interval=None) as server:
                endpoint = f"wss://localhost:{server.sockets[0].getsockname()[1]}"
                with (directory / "chromium.log").open("w+") as log:
                    process = subprocess.Popen([chrome, "--headless", "--no-sandbox", "--no-first-run",
                        "--disable-dev-shm-usage", "--disable-background-networking", "--no-proxy-server",
                        "--remote-debugging-port=0", f"--user-data-dir={profile}",
                        f"--ignore-certificate-errors-spki-list={pin}",
                        f"--disable-extensions-except={extension}", f"--load-extension={extension}",
                        "about:blank"], stdout=log, stderr=log)
                    browser = Browser(process, profile)
                    try:
                        await browser.open()
                        if identity_only:
                            popup = await browser.tab(f"chrome-extension://{extension_id}/popup.html")
                            await browser.until(popup, f"globalThis.chrome?.runtime?.id === '{extension_id}'")
                            for size, name in manifest["icons"].items():
                                icon = await browser.tab(f"chrome-extension://{extension_id}/{name}")
                                await browser.until(icon, f"document.images[0]?.naturalWidth === {size}")
                            print(f"PASS stable Chrome ID {extension_id} and all four icons", flush=True)
                        else:
                            await exercise(browser, peer, extension_id, fixture, endpoint)
                    except Exception:
                        log.seek(0)
                        print(log.read()[-4000:])
                        raise
                    finally:
                        if hasattr(browser, "socket"):
                            await browser.socket.close()
                        process.terminate()
                        process.wait(timeout=10)
        finally:
            http.shutdown()
            http.server_close()
            thread.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chrome", required=True, help="Chromium or Chrome for Testing executable")
    parser.add_argument("--identity-only", action="store_true", help="Check ID and logos from a fresh directory")
    args = parser.parse_args()
    asyncio.run(main(args.chrome, args.identity_only))
