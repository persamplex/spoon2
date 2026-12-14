# Spoon2

Spoon2 provides remote access to Chrome through authenticated WSS.

## Full Chrome DevTools Protocol (CDP)

For browser-level CDP, use the [Windows bridge](bridge/windows/README.md). It starts Chrome with a dedicated profile and local remote-debugging port, then tunnels the Chrome browser WebSocket unchanged to the server. CDP commands, results, events, and flattened child-target sessions pass through without method filtering.

From `bridge\windows`, run `Start-Spoon2.cmd` and paste the connection key from the panel on the first run. The bridge saves the connection after it authenticates. It launches Chrome with `--remote-debugging-port=9222` and a dedicated data directory by default. Chrome 136 and newer ignore remote-debugging switches for the default Chrome data directory, so the bridge uses `%LOCALAPPDATA%\Spoon2\ChromeProfile`. Log into sites in that separate profile and install any extensions needed there. Keep port 9222 bound to loopback; never expose it publicly.

A remote CDP client connects to `wss://YOUR_DOMAIN/spoon2/cdp/ws` and sends `Authorization: Bearer <SPOON2_OPERATOR_KEY>` in its WebSocket handshake. One remote operator can control the browser at a time.

## Chrome extension

The Manifest V3 extension in [extension](extension) remains available for Chrome's extension-debugger API use. Chrome limits that API to selected CDP domains; use the local bridge above for full browser-level CDP.

## Server

See [server setup](server/README.md) for Docker Compose and WSS route configuration.
