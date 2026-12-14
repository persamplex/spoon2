# Spoon2 full-CDP bridge for Windows

This local companion starts or connects to Chrome, then forwards the browser-level CDP WebSocket unchanged to Spoon2 over authenticated WSS. Commands, results, events, and flattened child-target sessions pass through without method filtering.

## Requirements

- Windows with Google Chrome installed.
- Python 3.10 or newer.
- Network access to the Spoon2 WSS endpoint.

The bridge launches Chrome with a dedicated data directory and a loopback-only debugging port. If a CDP server is already responding at the configured local URL, the bridge reuses that Chrome instead. Never expose port 9222 to the network.

## Install

From PowerShell in this directory:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -r ..\requirements.txt
```

## Run

Replace the host with the domain that serves Spoon2:

```powershell
py .\spoon2_bridge.py --server wss://YOUR_DOMAIN/spoon2/native/ws
```

The bridge asks for the shared secret used by the Spoon2 server. Do not put that secret in a command-line argument. It launches Chrome on `127.0.0.1:9222` and uses `%LOCALAPPDATA%\Spoon2\ChromeProfile` by default. You can override the browser path, profile, or CDP URL with `--chrome`, `--profile`, or `--cdp-url`.

After the bridge reports that the tunnel is ready, a CDP client connects to:

```text
wss://YOUR_DOMAIN/spoon2/cdp/ws
```

The client must send `Authorization: Bearer <SPOON2_OPERATOR_KEY>` in its WebSocket handshake. Only one operator CDP client can control the connected browser at a time. Stop the bridge with Ctrl+C.

Chrome 136 and newer require `--user-data-dir` to point to a non-default directory when remote debugging is enabled. This profile has separate cookies, site logins, and extensions; sign in and install needed extensions there.
