"""Authenticated full-CDP WebSocket tunnel for Spoon2 on Windows."""

import argparse
import asyncio
import getpass
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import ProxyHandler, Request, build_opener

from websockets.asyncio.client import connect

MAX_FRAME = 64 * 1024 * 1024
OPENER = build_opener(ProxyHandler({}))


def validate_loopback_url(value, allowed_schemes, label):
    parsed = urlparse(value)
    if parsed.scheme not in allowed_schemes or parsed.username or parsed.password:
        raise ValueError(f"{label} must use one of: {', '.join(allowed_schemes)}")
    host = parsed.hostname
    try:
        loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
    except (ValueError, TypeError):
        loopback = False
    if not loopback:
        raise ValueError(f"{label} must point to localhost or a loopback IP")
    return parsed


def chrome_path(override=None):
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file():
            return str(candidate)
        raise FileNotFoundError(f"Chrome executable not found: {candidate}")
    roots = [os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
             os.environ.get("LOCALAPPDATA")]
    candidates = [Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe"
                  for root in roots if root]
    candidates += [Path(path) for path in (shutil.which("chrome.exe"), shutil.which("chrome"))
                   if path]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise FileNotFoundError("Chrome was not found. Pass its path with --chrome.")


def profile_path(value=None):
    if value:
        return Path(value).expanduser().resolve()
    root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    return root / "Spoon2" / "ChromeProfile"


def browser_websocket(http_url):
    parsed = validate_loopback_url(http_url, ("http", "https"), "CDP URL")
    if parsed.query or parsed.fragment:
        raise ValueError("CDP URL cannot include a query or fragment")
    version_url = parsed._replace(path="/json/version", params="", query="", fragment="").geturl()
    request = Request(version_url, headers={"Accept": "application/json"})
    with OPENER.open(request, timeout=5) as response:
        data = json.loads(response.read(1_000_000))
    websocket_url = data.get("webSocketDebuggerUrl")
    if not isinstance(websocket_url, str):
        raise RuntimeError("Chrome did not return webSocketDebuggerUrl.")
    ws = urlparse(websocket_url)
    try:
        loopback = ws.hostname == "localhost" or ipaddress.ip_address(ws.hostname).is_loopback
    except (ValueError, TypeError):
        loopback = False
    if ws.scheme not in ("ws", "wss") or not loopback or not ws.path.startswith("/devtools/browser/"):
        raise RuntimeError("Chrome returned an unexpected CDP endpoint.")
    return websocket_url


def validate_server_url(value):
    parsed = urlparse(value)
    if parsed.scheme != "wss" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Server URL must be a clean wss:// URL.")
    if not parsed.path.rstrip("/").endswith("/spoon2/native/ws"):
        raise ValueError("Server URL must end with /spoon2/native/ws.")
    return parsed.geturl()


def read_secret():
    secret = os.environ.get("SPOON2_SECRET") or getpass.getpass("Spoon2 shared secret: ")
    try:
        valid = secret.isascii() and len(secret.encode("ascii")) >= 32
    except UnicodeEncodeError:
        valid = False
    if not valid:
        raise ValueError("Secret must contain at least 32 ASCII characters.")
    return secret


async def authenticate(socket, secret):
    raw = await asyncio.wait_for(socket.recv(), timeout=10)
    if not isinstance(raw, str):
        raise RuntimeError("Server sent a non-text authentication frame.")
    challenge = json.loads(raw)
    nonce = challenge.get("nonce")
    if challenge.get("type") != "auth.challenge" or challenge.get("version") != 1 \
            or not isinstance(nonce, str) or len(nonce) != 64:
        raise RuntimeError("Server sent an invalid authentication challenge.")
    proof = hmac.new(
        secret.encode("ascii"),
        ("spoon2.v1:" + nonce).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    await socket.send(json.dumps({"type": "auth.response", "proof": proof}))
    raw = await asyncio.wait_for(socket.recv(), timeout=10)
    if not isinstance(raw, str) or json.loads(raw).get("type") != "auth.ok":
        raise RuntimeError("Spoon2 server rejected the shared secret.")


async def relay(left, right):
    async for payload in left:
        await right.send(payload)


async def ensure_chrome(cdp_url, executable, profile):
    try:
        await asyncio.to_thread(browser_websocket, cdp_url)
        print("Using Chrome already listening on the local CDP port.", flush=True)
        return None
    except (URLError, OSError, RuntimeError, ValueError):
        pass
    executable = chrome_path(executable)
    profile.mkdir(parents=True, exist_ok=True)
    parsed = urlparse(cdp_url)
    port = parsed.port or 9222
    process = subprocess.Popen([
        executable,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--new-window",
        "about:blank",
    ], close_fds=True)
    print(f"Started Chrome with profile: {profile}", flush=True)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Chrome exited during startup (code {process.returncode}).")
        try:
            await asyncio.to_thread(browser_websocket, cdp_url)
            print(f"Chrome CDP is ready at {cdp_url}.", flush=True)
            return process
        except (URLError, OSError, RuntimeError, ValueError):
            await asyncio.sleep(.25)
    process.terminate()
    raise TimeoutError("Chrome did not expose CDP within 30 seconds.")


async def run_once(server_url, cdp_url, secret):
    browser_url = await asyncio.to_thread(browser_websocket, cdp_url)
    async with connect(browser_url, proxy=None, max_size=MAX_FRAME,
                      max_queue=4, compression=None, open_timeout=10) as browser:
        async with connect(server_url, proxy=None, max_size=MAX_FRAME,
                           max_queue=4, compression=None, open_timeout=15) as server:
            await authenticate(server, secret)
            print("Authenticated. Full CDP tunnel is ready.", flush=True)
            print("Operator endpoint: " + server_url.rsplit("/native/ws", 1)[0] + "/cdp/ws",
                  flush=True)
            tasks = {
                asyncio.create_task(relay(browser, server)),
                asyncio.create_task(relay(server, browser)),
            }
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            await asyncio.gather(*done, *pending, return_exceptions=True)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", required=True, help="WSS URL ending in /spoon2/native/ws")
    parser.add_argument("--cdp-url", default="http://127.0.0.1:9222",
                        help="Local Chrome CDP HTTP URL (default: %(default)s)")
    parser.add_argument("--chrome", help="Path to chrome.exe; auto-detected if omitted")
    parser.add_argument("--profile", help="Dedicated Chrome profile directory")
    args = parser.parse_args()
    server_url = validate_server_url(args.server)
    validate_loopback_url(args.cdp_url, ("http", "https"), "CDP URL")
    profile = profile_path(args.profile)
    secret = read_secret()
    delay = 1
    while True:
        try:
            await ensure_chrome(args.cdp_url, args.chrome, profile)
            await run_once(server_url, args.cdp_url, secret)
            print("Tunnel closed; reconnecting.", file=sys.stderr, flush=True)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"Connection failed: {error}", file=sys.stderr, flush=True)
        await asyncio.sleep(delay)
        delay = min(delay * 2, 30)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nSpoon2 bridge stopped.", flush=True)
