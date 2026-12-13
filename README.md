# Spoon2

A standalone Chrome Manifest V3 extension that sends CDP diagnostics for tabs you approve to a WSS server.

## Install

1. Extract the Spoon2 ZIP, or clone this repository.
2. In Chrome 120 or newer, open `chrome://extensions` and enable **Developer mode**.
3. Choose **Load unpacked** and select the extracted directory containing `manifest.json`, or the repository's `extension` directory.
4. Open the Spoon2 toolbar popup, enter the WSS endpoint and shared secret, and select **Connect**. The server must implement the [Spoon2 protocol](PROTOCOL.md).
5. Open a fully loaded HTTP or HTTPS tab and select **Approve current tab** in the toolbar popup. Repeat for each tab you want to share.

Use **Detach** for one tab or **Disconnect** to revoke all access and stop reconnecting. Navigation revokes the approval for that tab. Connection loss also clears approvals, and a fresh connection starts with zero sessions.

Spoon2 exposes a fixed set of Chrome diagnostics for page lifecycle and numeric performance metrics. The popup controls tab approval and revocation. The protocol is documented with wire examples and error codes in [PROTOCOL.md](PROTOCOL.md).

## Integration test

Run `python3 tests/browser_integration.py --chrome /path/to/chromium` on Linux with Chromium 120 or newer, Python with `websockets>=14`, and OpenSSL. The test starts its own browser profile, fixture pages and WSS endpoint. The fixture uses a temporary TLS certificate and a test-only tab metadata permission so the popup can be driven in headless mode.
