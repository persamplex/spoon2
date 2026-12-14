"""Run Chrome locally and tunnel its complete CDP WebSocket to Spoon2."""

import argparse
import asyncio
import getpass
import hmac
import ipaddress
import json
import os
from functools import partial
from pathlib import Path
import shutil
import subprocess
import time
from urllib.parse import urlparse
from urllib.request import ProxyHandler, build_opener
from websockets.asyncio.client import connect

from connection_settings import (
    WINDOWS_DATA, Connection, load_connection, parse_connection_key, save_connection, server_url,
)

connect_socket = partial(connect, proxy=None, max_size=64 * 1024 * 1024, max_queue=4, compression=None)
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
    with HTTP.open(version_url, timeout=5) as response:
        endpoint = json.load(response)["webSocketDebuggerUrl"]
    ws = local_url(endpoint, ("ws", "wss"))
    if not ws.path.startswith("/devtools/browser/"):
        raise ValueError("Chrome did not return a browser-level CDP endpoint.")
    return endpoint


def secret(device_id):
    variable = "SPOON2_DEVICE_SECRET" if device_id else "SPOON2_SECRET"
    value = os.getenv(variable) or getpass.getpass("Spoon2 device secret: " if device_id else "Spoon2 shared secret: ")
    if not value.isascii() or len(value) < 32:
        raise ValueError("The shared secret must be at least 32 ASCII characters.")
    return value


async def ensure_chrome(cdp_url, executable, profile, process):
    try:
        return process, await asyncio.to_thread(browser_ws, cdp_url)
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
            return process, await asyncio.to_thread(browser_ws, cdp_url)
        except Exception:
            await asyncio.sleep(.25)
    process.terminate()
    raise TimeoutError("Chrome did not open its CDP port.")


class AuthenticationRejected(Exception):
    pass


async def authenticate(socket, key, device_id):
    challenge = json.loads(await asyncio.wait_for(socket.recv(), 10))
    nonce = challenge.get("nonce")
    if challenge.get("type") != "auth.challenge" or challenge.get("version") != 1 \
            or not isinstance(nonce, str) or len(nonce) != 64:
        raise RuntimeError("Invalid Spoon2 authentication challenge.")
    proof = hmac.digest(key.encode("ascii"), ("spoon2.v1:" + nonce).encode(), "sha256").hex()
    response = {"type": "auth.response", "proof": proof}
    if device_id:
        response["device_id"] = device_id
    await socket.send(json.dumps(response))
    reply = json.loads(await asyncio.wait_for(socket.recv(), 10))
    if reply.get("type") != "auth.ok":
        raise AuthenticationRejected("Spoon2 rejected the connection key.")


async def relay(source, target):
    async for message in source:
        await target.send(message)


async def tunnel(browser_url, connection, on_ready):
    async with connect_socket(browser_url) as browser, connect_socket(connection.server) as server:
        await authenticate(server, connection.secret, connection.device_id)
        on_ready()
        print("Full CDP tunnel is ready.", flush=True)
        tasks = [asyncio.create_task(relay(browser, server)), asyncio.create_task(relay(server, browser))]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", help="WSS URL ending in /spoon2/native/ws")
    parser.add_argument("--cdp-url", default="http://127.0.0.1:9222")
    parser.add_argument("--chrome", help="Path to chrome.exe; auto-detected by default")
    parser.add_argument("--profile", help="Chrome profile directory")
    parser.add_argument("--device-id", help="Device ID shown in the Spoon2 panel")
    parser.add_argument("--setup", action="store_true", help="Replace the saved connection")
    args = parser.parse_args()
    if args.device_id and not args.server:
        parser.error("--device-id requires --server.")
    if args.setup and args.server:
        parser.error("--setup uses the connection key from the panel.")

    remember = False
    if args.server:
        connection = Connection(server_url(args.server), args.device_id, secret(args.device_id))
    else:
        connection = None if args.setup else load_connection()
        if connection is None:
            connection = parse_connection_key(getpass.getpass("Paste Connection key from Spoon2: "))
            remember = True

    def remember_on_connect():
        nonlocal remember
        if not remember:
            return
        try:
            save_connection(connection)
        except (OSError, RuntimeError) as error:
            print(f"Connected, but settings could not be saved: {error}", flush=True)
        else:
            print("Connection saved for next time.", flush=True)
        remember = False

    local_url(args.cdp_url, ("http", "https"))
    profile = Path(args.profile).expanduser() if args.profile else WINDOWS_DATA / "ChromeProfile"
    process, delay = None, 1
    while True:
        try:
            process, browser = await ensure_chrome(args.cdp_url, args.chrome, profile, process)
            await tunnel(browser, connection, remember_on_connect)
        except AuthenticationRejected as error:
            if not args.server:
                raise SystemExit(f"{error} Run Start-Spoon2.cmd --setup.") from None
            raise SystemExit(str(error)) from None
        except Exception as error:
            print(f"Connection failed: {error}", flush=True)
        await asyncio.sleep(delay)
        delay = min(delay * 2, 30)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (OSError, RuntimeError, ValueError) as error:
        raise SystemExit(str(error)) from None
    except KeyboardInterrupt:
        print("\nSpoon2 bridge stopped.", flush=True)
