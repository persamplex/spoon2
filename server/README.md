# Spoon2 server

Run the backend with Docker Compose and include `nginx.conf` inside the TLS virtual host. Compose publishes the container only at `127.0.0.1:19512`. The WSS path is `/spoon2/ws` and the health endpoint is `/spoon2/healthz`.

Create a root-readable `.env` next to `compose.yaml` before starting. Generate distinct values with `openssl rand -hex 32` for `SPOON2_SECRET` (the value entered in the extension) and `SPOON2_OPERATOR_KEY` (the HTTP diagnostics API). Optionally set `SPOON2_EXTENSION_ORIGIN=chrome-extension://EXTENSION_ID` to require one installed extension origin.

Start with `docker compose up -d --build`. Check the reverse proxy configuration with `nginx -t` before reloading it. Set Spoon2's Server URL to `wss://YOUR_DOMAIN/spoon2/ws`.

| GET path | Access | Result |
| --- | --- | --- |
| `/spoon2/healthz` | Public | Health status. |
| `/spoon2/api/sessions` | Operator bearer token | Number of connected extensions and IDs of approved tab sessions. |
| `/spoon2/api/metrics/<session-id>` | Operator bearer token | Numeric Chrome performance metrics for an approved tab. |

Send the operator key as `Authorization: Bearer <operator-key>`. Turn on Spoon2 in Chrome to connect compatible web tabs. Session IDs expire on detach, navigation, or disconnect. The API requests metrics on demand and sessions are kept in memory.

## Open a blank tab in a group

Turn on Spoon2 1.3 or newer to allow grouped tabs. In Spoon2 1.2, use **Let this server open grouped tabs**. From the server checkout, the operator can run:

```sh
docker exec -i spoon2 python - wss://YOUR_DOMAIN/spoon2/manage 'تست' < open_tab.py
```

The operator WebSocket uses the same bearer token as the HTTP API. The operator request is `{"type":"tab.open","group":"تست"}`. The bridge requires exactly one browser with tab actions enabled. The reply contains the group name and whether it was reused.

## Publish a Windows in-place update

Build the release with `python3 updates/package.py extension OUTPUT_DIRECTORY` from the repository root. Serve the versioned update ZIP, the separate `-install.zip` for fresh installations, `latest.json`, and `updates/Update-Spoon2.ps1` from `/var/www/spoon2-updates`, using the included Nginx configuration. Publish both ZIPs before atomically replacing `latest.json`. Bump the numeric manifest version for each new package.

The Windows script checks the package checksum and updates the folder the user already loaded. Chrome picks up the files when the user clicks Reload on that extension.
