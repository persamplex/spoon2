# Spoon2 development

- Keep `server/app.py` as the composition root. Keep settings in `config.py`,
  HTTP and WebSocket dispatch in `routing.py`, and peer authentication,
  heartbeat and forwarding in `connections.py`.
- Keep the registry and key derivation in `device_registry.py`. Use the shared
  page and card functions for new web pages. Put page-specific code beside
  its view and put shared styles in the theme. Use native buttons with the
  shared theme variants and `.button-group` for grouped actions.
- Keep the outer web shell and page panel fixed to the viewport. Put tall
  card content in a keyboard-focusable `.scroll-card` with vertical scrolling
  and no visible scrollbar. Keep the header and page actions outside that region.
  Use the shared `.page-panel` width for login, lists and detail views.
  Use the shared view transition for changes between panel states.
  Use `assets/spoon2.png` for both the site mark and favicon.
- Preserve the existing HTTP and WebSocket contracts unless the task calls
  for a change. Never log keys, browser payloads, or authorization headers.
- When changing enrollment, access checks or heartbeat, update the focused
  integration tests. Run `python -m unittest discover -s tests -p "test_server*.py"`
  with `websockets==16.0` installed. Commit project changes with their checks.

## Maintainer handover

Spoon2 pairs a Windows Chrome bridge with a single-admin web panel.
The main path is Home → Devices → device → saved website → Actions and Site rules.
The active client is in `bridge/windows/`. The extension is a separate legacy
diagnostics client. See `bridge/windows/README.md`, `server/README.md` and
`PROTOCOL.md` for their respective setup and contracts.

### Where to make changes

| Concern | Files relative to the repository root |
| --- | --- |
| Server start, environment and dispatch | `server/app.py`, `config.py`, `routing.py` in the same folder |
| Authentication, presence and management | `server/connections.py`, `device_admin.py`, `device_registry.py`, `panel_session.py` |
| Tab ownership, scoped actions and learning | `server/browser_tabs.py`, `sites.py`, `site_browser_actions.py`, `site_action_learning.py`, `chat_learning.js` |
| Models and Thinking | `server/thinking.py`, `server/site_choices.py`, `server/menu.js` and `server/web/pages/devices/site-choices.js` |
| Site activity | `server/site_logs.py` and `server/web/pages/devices/site-logs.js` |
| Named errors and reactions | `server/site_rules.py` and `server/web/pages/devices/site-rules.js` |
| HTTP /v1 and protocol | `server/api/http.py`, `protocol.py` |
| Key lifecycle, permissions and model routing | `server/api/keys.py`, `catalog.py` |
| Browser transactions, concurrency, memory and replies | `server/api/service.py`, `runner.py`, `parallel.py`, `memory.py`, `reply.py` |
| Home, dock, settings and chat | `server/web/pages/home/` and `server/web/pages/devices/devices.js` |
| Panel shell, icons, transitions, notifications | `server/web/shared/` |
| Device and site views | `server/web/pages/devices/` including `view.html`, `devices.css`, `sites.js` and `site-actions.js` |
| Web asset revision and response headers | `server/panel.py` |

### Runtime and maintenance guide

See [agent.md](agent.md) for request flow, releases, storage, tests and debugging.
All backend imports assume `server/` is on the Python path. Keep the API
package in the Docker context and check `.dockerignore` for new folders.

### Behavior to preserve

- /v1 uses port 8766 in the same event loop as the bridge. Only issued global or scoped keys
  may access it. Keep selector, browser and admin operations out of /v1.
  Reuse a page only for an exact conversation match in api/memory.py. Never resend on timeout or lost acknowledgment.
- Use the existing page and card helpers. Keep action tiles square, four per
  desktop row and two on small screens. Render only real actions. Respect
  reduced motion and keyboard focus. Auto Detect belongs inside Chat action.
- Auto Detect learns the three selectors from a manual turn in the selected tab.
  The final test requires current selector proofs, sends one number challenge
  and checks the exact reply. Do not retry sends on ambiguous results.
- Named errors store a name and a CSS selector. A separate site rule assigns a
  reaction. Deleting a rule keeps the detector. Renaming a detector keeps its
  link. Rules run during final tests and operator chat actions, not while idle.
  All conditions are opt-in. Preserve the mixed priority order on edit.
  Test sign-out and cache clearing only on isolated fixtures.
- Keep tab reuse bound to the target ID and origin. Idle cleanup considers
  only Spoon2-created tabs after 15 minutes. Restore registered device target
  IDs from managed_tabs on reconnect. Restarts clear admin sessions. Never expose Chrome port 9222.
- SQLite lives at `/data/devices.sqlite` in the Compose volume `device-data`.
  Preserve the volume and the existing device secret when deploying. Back up
  SQLite consistently before schema changes. Keep `.env` outside Git. Set
  `SPOON2_SECRET`, `SPOON2_OPERATOR_KEY` and `SPOON2_PANEL_PASSWORD` once each.
  The proxy supplies the origin. Do not add a panel-origin setting.

### Checks and release

Run from the repository root with Python 3.12. Browser tests use Playwright
and a Chrome for Testing executable. Use the versions and setup in
`.github/workflows/browser-test.yml`. Windows-specific checks are in
`.github/workflows/windows-bridge-test.yml`.

```sh
python -m pip install websockets==16.0 aiohttp==3.14.5 "openai>=2,<3" tiktoken==0.14.0 jsonschema==4.25.1
python -m unittest discover -s tests -p 'test_server*.py' -v
node tests/device_panel.cjs "$CHROME"
python tests/api_browser.py "$CHROME"
git diff --check
```

Production uses the contents of `server/` under `/opt/spoon2`. This is a
deployment copy. Compare with the intended Git revision before syncing. Keep
the host's environment, Nginx configuration and persistent data intact.
The panel is served by Python behind Nginx, with no frontend build step.
From the deployed directory, after syncing the reviewed server files, run

```sh
docker compose up -d --build --wait spoon2
curl -fsS http://127.0.0.1:19512/spoon2/healthz
curl -fsS https://hello.saow.dpdns.org/spoon2/healthz
```

Verify `https://hello.saow.dpdns.org/spoon2/panel/` references the new
revision and its assets return the expected content. Smoke-test login,
device → site → Chat action, Error handler, rules and breadcrumb navigation.
On failure restore the previous server files and image, check database
compatibility and repeat the health checks. Never remove the data volume.
