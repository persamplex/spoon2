# Spoon2 server

Run the backend with Docker Compose and include `nginx.conf` in the TLS virtual host. Compose publishes the container only at `127.0.0.1:19512`.

Create a root-readable `.env` next to `compose.yaml` before starting. Generate distinct values with `openssl rand -hex 32` for `SPOON2_SECRET` and `SPOON2_OPERATOR_KEY`. Optionally set `SPOON2_EXTENSION_ORIGIN=chrome-extension://EXTENSION_ID` to restrict the legacy extension diagnostics route to one installed extension.

Start with `docker compose up -d --build`. Check the reverse proxy configuration with `nginx -t` before reloading it.

| Route | Access | Use |
| --- | --- | --- |
| `/spoon2/ws` | Extension origin + HMAC secret | Existing extension diagnostics protocol. |
| `/spoon2/native/ws` | HMAC shared secret over WSS, no Origin header | Full-CDP Windows bridge. |
| `/spoon2/cdp/ws` | Operator bearer token, no Origin header | Raw CDP WebSocket tunnel to the connected browser. |
| `/spoon2/healthz` | Public | Health status. |
| `/spoon2/api/sessions` | Operator bearer token | Connected extension sessions. |
| `/spoon2/api/metrics/<session-id>` | Operator bearer token | Existing numeric metrics API. |

The full-CDP tunnel preserves CDP JSON text and binary WebSocket frames. It does not filter methods, results, or events. The bridge connects to Chrome through its loopback-only browser WebSocket, discovered from `http://127.0.0.1:9222/json/version`. Keep that local port off the public network.

The native bridge asks for the shared secret interactively. The CDP operator client must add `Authorization: Bearer <SPOON2_OPERATOR_KEY>` to its WebSocket handshake. The server accepts one native browser and one operator CDP connection at a time. WSS frames are capped at 64 MiB.

## Existing grouped-tab operation

The `/spoon2/manage` operator WebSocket remains available for opening a blank tab in a group. From the server checkout:

```sh
docker exec -i spoon2 python - wss://YOUR_DOMAIN/spoon2/manage 'تست' < open_tab.py
```

## Publish a Windows extension update

Build the extension package with `python3 updates/package.py extension OUTPUT_DIRECTORY` from the repository root.
