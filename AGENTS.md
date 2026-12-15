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

Paths in this table are relative to `server/`. The Windows launcher, connection
settings and bridge live under `bridge/windows/` at the repository root.

| Concern | Files |
| --- | --- |
| Startup, configuration and dispatch | `app.py`, `config.py`, `routing.py` |
| Browser connections, enrollment and presence | `connections.py`, `device_admin.py`, `device_registry.py`, `device_presence.py` |
| Panel sessions, static assets and revision | `panel_session.py`, `panel.py` |
| Target ownership and lifecycle | `browser_tabs.py`, `open_tab.py`, `api/page_pool.py`, `api/memory.py` |
| Site management, selector proofs and verification | `sites.py`, `site_action_learning.py`, `chat_learning.js`, `site_browser_actions.py` |
| Model choices and Thinking levels | `site_choices.py`, `menu.js`, `thinking.py` |
| Errors, rule order and reactions | `site_rules.py`, `system_rules.py`, `web/pages/devices/rule-order.js` |
| Activity and trace events | `site_logs.py`, `trace_log.py`, `web/pages/devices/site-logs.js` |
| API authentication, model catalog and Auto routing | `api/keys.py`, `api/catalog.py`, `api/auto.py` |
| HTTP, request parsing, tools and response formats | `api/http.py`, `api/protocol.py`, `api/options.py` |
| Shared execution, concurrency and reply decoding | `api/service.py`, `api/runner.py`, `api/parallel.py`, `api/reply.py` |
| Web shell, page templates and navigation | `web/index.html`, `web/shared/app/`, `web/pages/devices/view.html`, `web/pages/devices/devices.js`, `web/pages/home/home.js` |
| Devices, sites, downloads and action editors | `web/pages/devices/` |
| Playground, API keys and settings | `web/pages/home/` |
| Theme, cards, icons, breadcrumbs and motion | `web/shared/theme/`, `web/shared/components/`, `web/shared/motion/view-transition.js` |

### Request flow and access boundaries

- Compose maps the bridge and panel to `127.0.0.1:19512` (container 8765)
  and the OpenAI-compatible API to `127.0.0.1:19513` (container 8766).
  Both listeners share an event loop. Keep Chrome port 9222 private.
- The Windows bridge connects to `/spoon2/native/ws`. Panel sessions use
  `/spoon2/api/panel-session`. The panel sends device operations and Playground
  requests over `/spoon2/devices/ws`. Operator routes have separate access checks.
- Only issued global or site-scoped keys can access `/v1`. Keep browser,
  selector and admin operations outside it. Both `/v1/chat/completions` and
  `/v1/responses` go through `api/service.py` and `api/runner.py`.
- Explicit model IDs stay pinned. The optional `auto` alias ranks eligible
  online routes within the caller's scope and requested Thinking level before
  sending. It considers response time, load, matching conversation history and
  a 45-second failure penalty. Estimates are process-local. Never resend on a
  timeout or lost acknowledgment.
- Playground uses plain text. Clients opting into `replace_preview` accept both
  appended deltas and replacement previews when a site rewrites rendered text.
  The final answer is authoritative. Keep this option out of the public API
  parser. Validate tool calls and requested JSON formats before delivering them.
- Diagnose requests by trace ID across `api.plan`, `api.browser`, `api.stream`
  and `api.request` where present. Check stage timings, `first_response_ms`,
  `reused`, `preloaded`, `idle_result` and `preview_rewrites`. Keep message
  content, credentials and raw browser frames out of logs.

### Browser tabs and memory

- Use target IDs and verify origin. Persist Spoon2 ownership in `managed_tabs`
  before sending. Restore ownership on reconnect. Conversation fingerprints
  are in memory only. Never infer ownership from a matching URL alone.
- `api/parallel.py` multiplexes up to four concurrent API turns per browser.
  Keep interactive operations exclusive. Preserve the EcoGPT composer lock
  around input and send while allowing replies to stream independently.
- Prefer an exact scoped conversation prefix. Otherwise reserve a clean Idle
  Page for the requested site before creating a new target. A visible reserved
  page can qualify. Protect drafts, attachments and existing conversations.
  A transient readiness failure must not discard the reservation.
- Idle Page and Keep Alive are separate settings. Preloading defaults to off,
  with one spare per verified site when enabled (configurable from 1 to 10).
  Refill after active requests finish. A completed conversation is not a spare.
- Keep the newest completed conversation per site warm. Keep Alive defaults
  to 900 seconds and uses the configured `keep_seconds`. Older conversations
  become eligible for guarded cleanup. General panel tabs have a separate
  15-minute idle timer. Preserve checks for visibility, focus, active generation,
  drafts, media, attached clients and the last remaining browser tab.

### Panel and site actions

- Home, Devices, Playground, Settings and API use hash navigation. Keep device
  and site navigation in `device-details.js`. Use the shared transition for
  forward and back navigation, respect reduced motion, and preserve focus,
  dock keyboard controls, breadcrumbs and Escape handling.
- Keep action tiles square, four per desktop row and two on small screens.
  Render only real actions. Use the existing page and card helpers.
- Auto Detect belongs inside Chat action. Its automatic path finds the editor,
  observes controls before and after typing, sends one multiline numeric
  challenge and verifies the latest response body. Report the ready, sent and
  checking stages. Save and mark verified only after the exact answer matches.
- Manual learning observes a user turn. Manual final verification requires
  current proofs for input, send and answer selectors. Keep stale proofs from
  authorizing edited selectors. Do not retry an ambiguous send.
- Keep detection and replay aligned. Ignore hidden duplicates, bind Send to
  the correct composer, and recheck the complete message before clicking.
  Preserve GapGPT blank lines, code text and Stop state, DeepSeek's latest
  Markdown block, Fastpass response bodies and EcoGPT placeholder handling.
- Named errors store a name and a CSS selector. A separate site rule assigns a
  reaction. Deleting a rule keeps the detector. Renaming a detector keeps its
  link. Rules run during final tests and operator chat actions, not while idle.
  All conditions are opt-in. Preserve the mixed priority order on edit.
  Test sign-out and cache clearing only on isolated fixtures.

### Storage and deployment

See [agent.md](agent.md) for additional maintenance notes. Backend imports
assume `server/` is on the Python path. Check `server/.dockerignore` and
`server/Dockerfile` when adding runtime files. Restarts clear admin sessions.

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
