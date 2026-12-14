"""Run Chrome locally and tunnel its complete CDP WebSocket to Spoon2."""

import argparse
import asyncio
import getpass
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
from urllib.parse import urlparse
from urllib.request import ProxyHandler, Request, build_opener
from websockets.asyncio.client import connect

MAX_FRAME = 64 * 1024 * 1024
HTTP = build_opener(ProxyHandler({}))


def local_url(value, schemes):
    url = urlparse(value)
    try:
        local = url.hostname == "localhost" or ipaddress.ip_address(url.hostname).is_loopback
    except (ValueError, TypeError):
        local = False
    if url.scheme not in schemes or not local or url.username or url.password:
        raise ValueError(f"Expected a local URL using {', '.join(schemes)}.")
    return url


def chrome_path(value=None):
    if value:
        path = Path(value).expanduser()
        if path.is_file():
            return str(path)
        raise FileNotFoundError(f"Chrome not found: {path}")
    roots = (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
             os.environ.get("LOCALAPPDATA"))
    paths = [Path(root) / "Google/Chrome/Application/chrome.exe" for root in roots if root]
    paths += [Path(path) for name in ("chrome.exe", "chrome") if (path := shutil.which(name))]
    if path := next((p for p in paths if p.is_file()), None):
        return str(path)
    raise FileNotFoundError("Chrome not found. Set --chrome to chrome.exe.")


def browser_ws(cdp_url):
    url = local_url(cdp_url, ("http", "https"))
    if url.query or url.fragment:
        raise ValueError("CDP URL cannot have a query or fragment.")
    version_url = url._replace(path="/json/version", params="", query="", fragment="").geturl()
    with HTTP.open(Request(version_url), timeout=5) as response:
        endpoint = json.load(response)["webSocketDebuggerUrl"]
    ws = urlparse(endpoint)
    local_url(endpoint, ("ws", "wss"))
    if not ws.path.startswith("/devtools/browser/"):
        raise ValueError("Chrome did not return a browser-level CDP endpoint.")
    return endpoint


def server_url(value):
    url = urlparse(value)
    if url.scheme != "wss" or not url.hostname or url.username or url.password \
            or url.query or url.fragment or url.path.rstrip("/") != "/spoon2/native/ws":
        raise ValueError("Use wss://HOST/spoon2/native/ws.")
    return url._replace(path="/spoon2/native/ws").geturl()


def secret(device_id):
    variable = "SPOON2_DEVICE_SECRET" if device_id else "SPOON2_SECRET"
    value = os.getenv(variable) or getpass.getpass("Spoon2 device secret: " if device_id else "Spoon2 shared secret: ")
    if not value.isascii() or len(value) < 32:
        raise ValueError("The shared secret must be at least 32 ASCII characters.")
    return value


async def ensure_chrome(cdp_url, executable, profile, process):
    try:
        await asyncio.to_thread(browser_ws, cdp_url)
        print("Using Chrome already on the CDP port.", flush=True)
        return process
    except Exception:
        if process and process.poll() is None:
            raise RuntimeError("Chrome is running but its CDP endpoint is unavailable.")
    profile.mkdir(parents=True, exist_ok=True)
    port = urlparse(cdp_url).port or 9222
    process = subprocess.Popen([
        chrome_path(executable), f"--remote-debugging-port={port}",
        f"--user-data-dir={profile}", "--no-first-run",
        "--no-default-browser-check", "--new-window", "about:blank",
    ], close_fds=True)
    print(f"Started Chrome with profile: {profile}", flush=True)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Chrome exited with code {process.returncode}.")
        try:
            await asyncio.to_thread(browser_ws, cdp_url)
            return process
        except Exception:
            await asyncio.sleep(.25)
    process.terminate()
    raise TimeoutError("Chrome did not open its CDP port.")


async def authenticate(socket, key, device_id):
    challenge = json.loads(await asyncio.wait_for(socket.recv(), 10))
    nonce = challenge.get("nonce")
    if challenge.get("type") != "auth.challenge" or challenge.get("version") != 1 \
            or not isinstance(nonce, str) or len(nonce) != 64:
        raise RuntimeError("Invalid Spoon2 authentication challenge.")
    proof = hmac.new(key.encode("ascii"), ("spoon2.v1:" + nonce).encode(),
                     hashlib.sha256).hexdigest()
    response = {"type": "auth.response", "proof": proof}
    if device_id:
        response["device_id"] = device_id
    await socket.send(json.dumps(response))
    reply = json.loads(await asyncio.wait_for(socket.recv(), 10))
    if reply.get("type") != "auth.ok":
        raise RuntimeError("Spoon2 rejected the shared secret.")


async def relay(source, target):
    async for message in source:
        await target.send(message)


async def tunnel(remote_url, cdp_url, key, device_id):
    async with connect(browser_ws(cdp_url), proxy=None, max_size=MAX_FRAME,
                       max_queue=4, compression=None) as browser:
        async with connect(remote_url, proxy=None, max_size=MAX_FRAME,
                           max_queue=4, compression=None) as server:
            await authenticate(server, key, device_id)
            print("Full CDP tunnel is ready.", flush=True)
            print("Operator endpoint: " + remote_url.removesuffix("/native/ws") + "/cdp/ws",
                  flush=True)
            tasks = [asyncio.create_task(relay(browser, server)),
                     asyncio.create_task(relay(server, browser))]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            await asyncio.gather(*done, *pending, return_exceptions=True)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", required=True, help="WSS URL ending in /spoon2/native/ws")
    parser.add_argument("--cdp-url", default="http://127.0.0.1:9222")
    parser.add_argument("--chrome", help="Path to chrome.exe; auto-detected by default")
    parser.add_argument("--profile", help="Chrome profile directory")
    parser.add_argument("--device-id", help="Device ID shown in the Spoon2 panel")
    args = parser.parse_args()
    remote = server_url(args.server)
    local_url(args.cdp_url, ("http", "https"))
    profile = Path(args.profile).expanduser() if args.profile else \
        Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData/Local")) / "Spoon2/ChromeProfile"
    key = secret(args.device_id)
    process, delay = None, 1
    while True:
        try:
            process = await ensure_chrome(args.cdp_url, args.chrome, profile, process)
            await tunnel(remote, args.cdp_url, key, args.device_id)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"Connection failed: {error}", flush=True)
        await asyncio.sleep(delay)
        delay = min(delay * 2, 30)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nSpoon2 bridge stopped.", flush=True)
