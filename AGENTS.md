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
