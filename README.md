# Spoon2

A standalone Chrome Manifest V3 extension that sends CDP diagnostics for tabs you approve to a WSS server.

## Install

1. Extract the Spoon2 ZIP, or clone this repository.
2. In Chrome 120 or newer, open `chrome://extensions` and enable **Developer mode**.
3. Choose **Load unpacked** and select the extracted directory containing `manifest.json`, or the repository's `extension` directory.
4. Open the Spoon2 toolbar popup, enter the WSS endpoint and shared secret, and select **Connect**. The server must implement the [Spoon2 protocol](PROTOCOL.md).
5. Select **Approve all open tabs** in the toolbar popup to share diagnostics from all currently loaded HTTP and HTTPS tabs across regular Chrome windows. Select **Current tab** to approve just the active tab.

Bulk approval applies to the tabs open at the time you click. Chrome UI, extension pages, private tabs and tabs that are still loading are skipped. Click the button again when a new tab is ready.

Use **Detach** for one tab or **Disconnect** to revoke all access and stop reconnecting. Navigation revokes the approval for that tab. Connection loss also clears approvals, and a fresh connection starts with zero sessions.

Spoon2 exposes a fixed set of Chrome diagnostics for page lifecycle and numeric performance metrics. The popup controls tab approval and revocation. The protocol is documented with wire examples and error codes in [PROTOCOL.md](PROTOCOL.md).

## Open grouped tabs

Enable **Let this server open grouped tabs** after connecting. An authenticated operator can open one blank tab in a named group in the last focused regular Chrome window. Spoon2 reuses an exact group name. The permission expires on disconnect and is independent of CDP diagnostics approval.

## Backend

See the [server setup](server/README.md) for Docker Compose, Nginx, and the authenticated diagnostics API.

## Integration test

Run `python3 tests/browser_integration.py --chrome /path/to/chromium` on Linux with Chromium 120 or newer, Python with `websockets>=15`, and OpenSSL. The test starts its own browser profile, fixture pages and WSS endpoint. The fixture uses a temporary TLS certificate and runs the unmodified extension in headless mode.
