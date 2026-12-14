# Spoon2

A standalone Chrome Manifest V3 extension that sends CDP diagnostics for tabs you approve to a WSS server.

## Install

1. For a fresh install, extract the package named `Spoon2-VERSION-install.zip`, or clone this repository.
2. In Chrome 120 or newer, open `chrome://extensions` and enable **Developer mode**.
3. Choose **Load unpacked** and select the extracted directory containing `manifest.json`, or the repository's `extension` directory.
4. Open Spoon2, enter the WSS endpoint and shared secret, and select **Turn on**.

While on, Spoon2 shares numeric diagnostics from loaded HTTP and HTTPS tabs in regular Chrome windows and lets the authenticated server open blank grouped tabs. New web tabs join automatically after loading. **Turn off** disconnects and revokes both capabilities. When updating from a version with separate approval controls, turn on Spoon2 once to enable the combined permission. Saved connection settings are retained.

A green dot appears next to the tab title while Spoon2 runs a command. It briefly stays visible after the command finishes.

The [protocol](PROTOCOL.md) documents the diagnostics and grouped-tab actions.

## Update the existing Windows installation

Download `Update-Spoon2.ps1` from the update endpoint on the Spoon2 server and run it against the directory already loaded in Chrome. The script downloads the latest ZIP, verifies its checksum, and updates the same directory. In `chrome://extensions`, click **Reload** on the existing Spoon2 card to load the new files. Chrome keeps the extension ID and its saved settings when reloading that directory. Fresh packages use a fixed manifest public key, and the updater preserves the existing identity for both older keyless and newer keyed installs. If Chrome already shows two entries, choose the directory belonging to the entry you want to keep. Use the update package without the `-install` suffix for manual updates of older keyless copies.

```powershell
Unblock-File -LiteralPath .\Update-Spoon2.ps1
powershell -NoProfile -ExecutionPolicy RemoteSigned -File .\Update-Spoon2.ps1 -ExtensionPath 'C:\path\to\existing\Spoon2'
```

## Open grouped tabs

Turn on Spoon2 to enable grouped tabs. An authenticated operator can open one blank tab in a named group in the last focused regular Chrome window. Spoon2 reuses an exact group name. Each connection enables these actions while the Spoon2 switch is on.

## Backend

See the [server setup](server/README.md) for Docker Compose, Nginx, and the authenticated diagnostics API.

## Integration test

Run `python3 tests/browser_integration.py --chrome /path/to/chromium` on Linux with Chromium 120 or newer, Python with `websockets>=15`, and OpenSSL. The test starts its own browser profile, fixture pages and WSS endpoint. The fixture uses a temporary TLS certificate and runs the unmodified extension in headless mode.
