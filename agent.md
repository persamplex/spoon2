# Spoon2 engineering handover

Read [AGENTS.md](AGENTS.md) for repository rules and release checks. The
[server guide](server/README.md) covers deployment and client contracts.

## Project map

| Directory | Role |
| --- | --- |
| server/ | Python entry point, device enrollment, bridge, panel sessions, rules and automation |
| server/api/ | Text gateway for both public HTTP and Playground |
| server/web/shared/ | Page creation, navigation helpers, icons, transitions, notifications and theme |
| server/web/pages/home/ | Home, dock, keys, settings and chat behavior and styles |
| server/web/pages/devices/ | Panel template including Home sections, devices, site editors, detection and rules |
| bridge/windows/ | Active Chrome transport and saved connection settings |
| extension/ | Legacy diagnostics client |
| updates/ | Distribution assets |
| tests/ and .github/workflows/ | Server, Chromium, SDK, panel and Windows checks |

## Trace a request

1. app.py constructs the shared registry and connections. routing.py handles
   bridge and panel traffic on 8765. api/http.py serves /v1 on 8766.
   The proxy exposes HTTPS and WSS. Keep both host ports on loopback.
2. api/keys.py authenticates bearer keys. device_admin.py handles panel
   WebSocket actions after session checks. The Playground uses api-playground
   and receives progress frames. Never put a permanent API key in the UI.
3. Both paths use api/service.py. api/protocol.py validates text requests and
   builds HTTP frames. api/catalog.py resolves a verified device, URL, recorded
   selectors, rules, model and effort. A model ID selects one site and device.
4. api/parallel.py routes commands by ID through one reader. Four slots per
   browser share the operator lock. Extra requests wait within the 90 s budget.
   Raw CDP and interactive setup need exclusive access. Keep the Windows
   bridge independent of site behavior.
5. api/memory.py matches exact completed prefixes within a key, user, model,
   effort and configuration. It claims the target before awaiting I/O.
   A changed or missing tab starts fresh. Up to 12 conversations per device
   are retained in RAM. The idle threshold is 15 minutes. Only managed tabs
   qualify for retirement. Parallel turns branch from completed history.
6. api/runner.py checks editor readiness and replays menu paths on new tabs.
   site_browser_actions.py replaces drafts in the selected composer and
   verifies text at click time. Never retry an ambiguous click. An invalid
   JSON envelope can trigger one corrective prompt in the same tab.
7. api/reply.py extracts the leading content string. Never stream tool_calls
   or execute them. Live reads target 40 ms including the browser round trip.
   A slow connection or a site that batches DOM updates can still delay
   chunks. Final stability and busy checks are separate from live delivery.
   A changed prefix after emission ends the stream with an error.
8. site_logs.py retains 50 metadata events per site. Correlate x-request-id
   without its req_ prefix. Never record prompts, answers, tokens or cookies.

## Changes and extension points

- The former server/api_*.py modules now live in server/api/. Import api.*
  from the server working directory. Keys are independent of routing.
  Keys are named in Home → API. Both SQLite key tables gain a name column
  on startup. Empty names preserve existing keys. Authorization still uses
  the digest and scope. Names have no authorization role.
- thinking.py resolves Low, Medium and High per device and URL. site_choices.py
  persists manual choice-map overrides, follows renames and cleans up deletion.
  Auto removes an override. Add aliases in thinking.ALIASES. Unrecognized
  choices stay available for manual mapping. The UI omits unsupported levels.
  Default leaves the site setting alone. Playground resets its transcript
  when the selected level changes. HTTP accepts reasoning_effort for Chat
  Completions and reasoning.effort for Responses. Both use the same path.
- Add a panel section in pages/devices/view.html and pages/home/home.js.
  Reuse shared icons, buttons and internal scroll regions. panel.py hashes
  the web tree. Verify the served revision after each deployment.
- Edit the protocol and SDK fixture together. Keep site rules and selector
  checks inside the shared browser path. Retain the single-reader invariant.
  For latency issues isolate site generation, browser transport and SSE proxy
  buffering. Check Settings → Live streaming before tuning timing.

## Release checklist

Run the commands in AGENTS.md. tests/test_server_api.py covers names, effort
resolution, HTTP and JSON. tests/test_server_tabs.py covers concurrency.
tests/device_panel.cjs checks mobile and desktop. tests/api_browser.py uses
a local fixture with the SDK and Chromium. Avoid sending customer data to
external sites during checks.

Back up SQLite using the SQLite backup API. Preserve .env and device-data.
For the package migration include server/api/, server/thinking.py, Dockerfile
and .dockerignore. Retire only the superseded tracked api_*.py files.
Verify health, session, model listing, saved key counts and web asset hashes.
A rollback to code using positional key inserts needs the matching pre-upgrade
schema. Preserve newer data before restoring a backup.
