# Spoon2 server

Run the backend with Docker Compose and include `nginx.conf` in the TLS virtual host. Install `nginx-rate-limits.conf` in the Nginx `http` context, such as `/etc/nginx/conf.d/`, before loading the virtual host configuration. Compose publishes the container on loopback ports `19512` (panel and bridge) and `19513` (text API).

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

## Devices panel

Set `SPOON2_PANEL_PASSWORD` in the server's `.env` file to a password you choose.
Use printable ASCII characters without leading or trailing spaces. Nginx limits requests to the panel session endpoint per client IP.
The device-management WebSocket checks the request host against the browser origin. Nginx supplies the host and HTTPS scheme; no panel-origin environment variable is needed. Remove `SPOON2_PANEL_ORIGIN` from older installations.
Recreate the container to apply changes and open `https://YOUR_DOMAIN/spoon2/panel/`.
Remove the previous `SPOON2_PANEL_KEY` and `SPOON2_DEVICE_ADMIN_KEY` entries
when migrating. You can reuse the previous admin key as your password.

The panel has one administrator role. It uses a secure HTTP-only session
cookie that survives page refreshes for up to eight hours. Locking the panel
revokes the session. Restarting the server clears active panel sessions.

Authenticated clients can read `GET /spoon2/api/devices` using the session
cookie. The panel checks presence every two seconds. Connection events and
panel API requests are logged as JSON with a trace identifier.

### Add a panel page

Put the view fragment and page features in `web/pages/<name>/`. Export one call
to `createPage({ title, description, view, mount })` and add it to the route map
in `web/shared/app/app.js`. Links use `#<name>`. The function supplies the shell,
heading and action area. Add `data-page-action` to an action in the fragment to
move it into the header. Use the mount function's abort signal to clean up timers
and pending work on navigation.

Use the shared theme for buttons, fields, panels and card grids. Render a grid
with `createCardList(list, { key, create, update })` and return a stable key for
each item. It keeps existing card nodes and animates cards when layout positions
change. It respects the browser's reduced motion preference.

### Publish the Windows download

From the repository root, build and install the BAT served by Nginx:

```sh
python3 bridge/package_windows.py /tmp/Spoon2.bat
install -m 644 /tmp/Spoon2.bat /var/www/spoon2-updates/Spoon2.bat
```

The archive is embedded in the BAT. Users still need Python and Chrome.
The **Download** dialog has a Windows download; the other platforms are unavailable.

### Register Windows devices

Use the panel password to add a device and choose **Show connection key**.
Paste that key into `Start-Spoon2.cmd` on first run. It includes the host, device
ID and per-device secret, and the launcher saves it after a successful login.
Registered entries and last-seen timestamps use the Compose `device-data`
volume. Keep the server's shared secret stable because device keys are derived
from it.

The server checks Windows bridge presence with a WebSocket Ping every 15 seconds
and waits up to 8 seconds for a Pong. Chrome extensions retain their existing
heartbeat. The operator CDP endpoint still requires exactly one connected bridge.

### Browser tabs

Preview and Auto Detect reuse the remembered tab on the same origin or one
exact URL match. Multiple exact matches require a choice in the browser.
Only tabs opened by Spoon2 qualify for cleanup. A
heartbeat checks one candidate at a time after 15 minutes without a command
and 15 continuous minutes hidden. Visible tabs, other origins, drafts, dialogs,
frames, active media, busy pages and the last tab are skipped. Missing visibility
history prevents closure. Registered devices retain the initial URL and target ID
across reconnects. A reconnect starts a fresh grace period. Untracked old tabs
and personal tabs are never adopted for cleanup.

### Run a site action through the operator API

Open **Chat action**, enter the CSS selectors for Input box, Send button and
Answer box, and test each element. The read-only element tests require one
visible match. Open the saved URL once. Spoon2 keeps using the selected tab
when its address changes within the same website. Pick only the latest answer
text. If the conversation has no answer yet, create one manually before testing.
Leave the input empty before the final test.

Alternatively, open **Chat action** and select **Auto Detect** to open or focus the saved website on the
connected browser. When the panel says the tab is ready, send a message manually
and wait for its answer. Detection runs for up to 45 seconds. If all three
selectors pass, the panel saves them and enables the final test. Partial matches
stay in the dialog and no chat text is saved. Prefer clicking Send for icon-only
buttons. Detection follows the actual editor, submit control and new assistant
or streaming message nodes in the current document. If results are ambiguous,
set the missing fields manually. Embedded frames and closed shadow roots
are outside this detector. The log reports missing field names only.

**Run final test** sends one random number challenge. The selectors are saved
and the card shows Verified only if the answer is exactly that number.

Connect to `wss://HOST/spoon2/manage` with
`Authorization: Bearer OPERATOR_KEY`, send one JSON message, and read one reply.
Use the registered device ID (the ID field in the device connection key) and
the URL as saved in the panel. Keep both keys private.

```json
{"type":"site.action","id":"DEVICE_ID","url":"https://example.com/chat","kind":"input-box","message":"Hello"}
```

Open another WebSocket for each subsequent action. Send the same fields with
`kind` set to `send-button` to submit the text, then call `answer-box` once an
answer is available. The `message` field is only used for `input-box`.
The first two actions return `{"result":{"ok":true}}`. The answer action adds
`answer` to `result`, using the text currently available. Missing elements and
other failures return an `error.code` such as `tab_missing`, `element_missing`,
or `selector_required`.

### Site error rules

Open **Error handler → Add error** to name a detector and enter its CSS
selector. Test checks visibility only. The library stores up to 20 detectors
per site and device. Click one to edit or delete it. Names can include spaces
and Persian letters. Saving a detector alone never runs a reaction.

Under **Site rules**, choose **+**, select a saved detector and set its
reaction. Each detector can have one rule. Renaming a detector updates its
rule. Removing a rule keeps the detector. Deleting a linked detector asks
for confirmation and removes the rule too. Existing combined rules migrate
automatically on startup.

During final verification and each operator chat action, the first visible
match in creation order stops the action and returns the code. No message is
automatically resent. Report only leaves the tab alone. Reload affects this tab.
Clear site cache & reload deletes Cache Storage for the origin, shared by its tabs,
then reloads. Cookies, local storage and the global HTTP cache are untouched.
Only one reload per tab is attempted per minute. Rules do not monitor idle tabs.

**Clear cookies & sign out** requires explicit confirmation on save. It clears
cookies and local storage for the configured origin and session storage in the
selected tab, then reloads. It may affect related tabs. It does not revoke
server sessions or delete IndexedDB, Cache Storage or unrelated browser profiles.

### Optional conditions

Choose **Add rule** to assign one of the conditions below or a saved CSS
detector. Only explicitly saved rules appear. Drag the handle or use its
arrow keys to change priority. The first matching rule wins at each check.
Deleting a rule returns its condition to the menu. Previously saved reactions
are retained unless disabled.

- No reply checks for a new nonempty answer within 28 seconds of sending.
  A different answer that fails the number challenge remains a mismatch.
  Operator clients must poll answer-box after send-button to observe timeouts.
  An identical repeated answer cannot be distinguished by text alone.
- Site unavailable checks Chrome navigation failures, offline status and main
  document HTTP 5xx responses during chat actions. Missing tabs, wrong origins,
  missing selectors and application-specific error banners are separate.
- Device offline reports a missing or disconnected bridge on chat requests.
  A disconnected device cannot run recovery commands.

Reload options share the existing cooldown. No retries resend a message.

### Models and Thinking

Both tiles share the same menu recorder. Default always leaves the current
website selection alone. Open Record menu and choose an option on the
connected device within 45 seconds. Review the proposed names before saving.
The recorder follows up to eight controls in one document and suggests enabled
siblings from semantic menus. Cross-origin frames, shadow roots and menus
that require hover or trusted pointer events may need site-specific support.

Add or edit a path with one helper call per line. Use JSON double quotes.

```js
click("#models");
click("[role=option]", "Fast");
```

Test performs real clicks on the saved origin. Success confirms dispatch,
not the site's final selection. The server stores structured steps and never
evaluates editor text. Saved options are independent per site, device and tile.

Thinking also records native range controls. Choose a level or drag the
slider during recording. Small discrete sliders suggest all levels. Large
or continuous sliders record the selected value only. A second argument
on a range step is its numeric value as a string.

Logs shows the newest 50 action outcomes for the selected site and device.
Opening the card and Refresh both read the current history. Read-only list
requests are excluded. Entries contain a timestamp, event, kind, outcome
and trace ID. Request bodies, selectors, credentials and chat text are excluded.

## Webs2API

Serve the text API under `https://HOST/v1`. The panel password enables device
enrollment and the API listener. Include the /v1/ location from nginx.conf.
Keep port 19513 on loopback. The existing operator WebSocket remains separate.

1. Choose a new-chat URL on an authorized device and verify Chat action.
2. In Home → API, optionally enter a key name (up to 64 characters), create a key and copy it immediately to
   your server's secret store as OPENAI_API_KEY. Only a SHA-256 digest persists.
   Revoking a key prevents subsequent requests. Global keys can use all verified
   sites, including future additions. Settings can pause global keys and
   enable site-specific creation. Existing scoped keys stay scoped.
3. Use a current openai Python client. Keep automatic retries off because
   an interrupted response may follow a successful send.

```python
from openai import OpenAI

client = OpenAI(base_url="https://HOST/v1", timeout=100, max_retries=0)
model = client.models.list().data[0].id
reply = client.chat.completions.create(
    model=model, messages=[{"role": "user", "content": "Hello"}]
)
print(reply.choices[0].message.content)
```

| Endpoint | Contract |
| --- | --- |
| GET /v1/models, GET /v1/models/{id} | Default plus saved model choices for the verified site |
| POST /v1/chat/completions | model, messages, optional reasoning_effort and stream |
| POST /v1/responses | model, input, optional instructions, reasoning.effort and stream |

A missing effort leaves the current website setting alone. Under Devices → site → Thinking, map saved menu paths to low, medium and high.
Known labels such as Fast, Medium and Hard are recognized automatically.
Select Auto to remove a manual mapping. The Playground only offers resolved levels.
Use reasoning_effort in Chat Completions or reasoning.effort in Responses.
Existing recorded names still work unless they conflict with a mapped level. Default skips the model picker. The API cannot discover the
actual site default. Model IDs change if a choice is renamed.

The HTTP server and browser bridge share an event loop and device lock.
Only verified sites are routable. Up to four API or Playground requests run concurrently per device.
Extra requests wait within the 90-second deadline. One reader routes replies
by command ID. Only one request can claim a retained tab. Overlapping requests
with the same history branch into separate tabs. Raw CDP and setup are exclusive. Use dedicated
browser profiles with fresh-chat URLs. All tabs on a device share cookies
and site storage. Websites may retain prompts or charge for extra turns.

Send the complete transcript to Spoon2. With memory enabled only the new
suffix goes to a matching browser tab. Clients sharing a key should provide
a distinct user string per conversation. Matching uses the key, user, model,
effort, settings generation, selector configuration and exact transcript
prefix including the previous assistant reply. A missing or changed tab,
expired memory or divergent history starts a new chat. Single messages start
new chats. Conversation fingerprints live in RAM and reset when the
bridge reconnects or the server restarts. A tool call is matched by call ID,
function and arguments. Only a validated, complete reply is retained.
Different tools, response formats or API families start separate chats.

### Settings for browser pages

- Conversation memory reuses matching chats. Disabling it closes a new
  request tab after its reply. A subsequent matching tool turn includes
  the new messages and a short format reminder without the full tool catalog.
- Idle Page is off by default. Choose 1–10 background pages per verified site
  on each connected device. Configure a fresh-chat URL. The pool fills one
  page at a time and replaces claimed tabs. A missing, changed or occupied
  page falls back to a new tab.
- Keep Alive Page defaults to 900 seconds. Set 1–86400 seconds from the
  last completed reply. Disabling the timer keeps conversations open while
  memory is on and can increase RAM use. Expiry never applies to a reserved
  idle page. Cleanup checks once per second and defers while the device is
  in use or the page is visible, attached, busy, edited or the last tab.
- In api.browser logs, preloaded identifies a claimed idle page, reused
  identifies a resumed conversation, and history_skipped counts omitted
  turns. api.page records preload and retirement events.

For ordinary text, settings apply to Playground and both HTTP endpoints. JSON mode requests
a content string followed by a tool_calls array. Only content is delivered.
Live SSE follows visible text changes. Disable live updates to validate the
whole reply before sending. Invalid formatting allows one corrective turn,
never an automatic resend after an ambiguous send. Correction cannot detect
factual errors. Incompatible edits after streaming starts terminate the
stream with an error. Disabled JSON mode returns raw text without correction.

Limits are 128 turns, 131,072 new input characters, 32,000 output characters,
256 KiB HTTP bodies and 90 seconds per transaction. The normal reply timeout is
28 seconds. EcoGPT generation indicators extend this to 70 seconds within
the same transaction deadline. The Thinking placeholder is excluded from
the answer. Only the prose body can supply a reply. The browser trace counts
busy and placeholder samples and records first_text_ms after submission.
Structured response validation failures appear in Site Logs as reply_* outcomes.
DOM timing can lead to incomplete answers.
Inspect site Logs with the request ID without its req_ prefix.

### OpenCode and OpenAI-compatible clients

Use the OpenAI-compatible provider with the /v1 base URL and a model ID
from GET /v1/models. Use one choice, store=false and full message history.
Server installations outside Docker need tiktoken==0.14.0 and jsonschema==4.25.1
in addition to the HTTP dependencies. Docker caches o200k_base at build time.

- Chat accepts max_completion_tokens or its legacy alias max_tokens, stop
  and stream_options.include_usage. Responses accepts max_output_tokens.
  Limits apply to visible output using o200k_base. A truncated answer ends
  with length or response.incomplete. An oversized tool call is withheld.
  Usage estimates count serialized input and visible output locally. The
  website controls actual generation, hidden reasoning and billing.
- Function tools support auto, none, required, named choices and multiple
  calls. The website receives the supplied descriptions and schemas. Spoon2
  validates the returned names and JSON arguments. Only the client can
  execute a call. Review client permissions before allowing actions. Send
  tool results as tool messages or function_call_output with matching IDs.
- Use response_format or Responses text.format for json_object and
  json_schema. Output schemas and strict function schemas are validated
  locally. References, schema IDs and regex keywords are rejected.
  Invalid structured replies return 502. Website compliance varies.
- Tool and JSON requests use their own format instructions and support conversation memory.
  With Live streaming on, normal answers can stream with optional tools,
  token limits and stop sequences. Only the content string is streamed.
  The server holds back incomplete stop sequences and unstable token
  boundaries. Tool calls, required or named tool choices and strict JSON
  output are buffered for validation. A website may render text all at once.
  Compare api.first_delta and api.stream by trace_id for first delivery,
  live delta count and total time. No response text is logged.
- Sampling fields (temperature, top_p, penalties, seed), metadata, cache,
  service tier and verbosity hints are accepted for compatibility. They
  do not control the website. Reasoning effort uses configured site menus.
  Storage, previous_response_id, built-in hosted tools, logprobs, media
  and non-text endpoints are unavailable.

### Investigating a generation failure

Match the x-request-id header (without req_) to Site Logs and the container
trace_id. Filter with docker compose logs --since 15m spoon2 | grep -F ID.
api.plan describes the size and options of a routed request. api.browser
reports the last stage, first arrival times in milliseconds since dispatch,
tab reuse, attempt, snapshot count and available length diagnostics. Browser
lengths use JavaScript UTF-16 units while Python counts Unicode code points.
api.request reports endpoint, HTTP status, outcome and total duration.
A stream can end with stream_interrupted after HTTP 200.

For input_protected_draft, inspect the composer for unrelated attachments.
A sole EcoGPT pasted-text card is checked against its full document text
on insertion and immediately before the click. A previous tool prompt with
the Spoon2 envelope can be cleared on API draft recovery. A mismatching
preview alone never authorizes a send. For option_missing check the models
or thinking stage and the one-based menu_step before re-recording a choice.
Never include prompt bodies, page contents, credentials or selectors in logs.

For EcoGPT function requests that become a pasted-text card, Spoon2 adds
a short JSON response instruction outside the card. Both the unmodified
transcript and this exact instruction are verified again before sending.
Other text and attachments still block submission.
For tool calls, the guide lists the allowed names when they fit in 1,600
characters. With repair enabled, an invalid completed tool response allows
one formatting correction in the same tab. No tool is executed by Spoon2.
The trace includes repair_reason. The corrected output must independently
pass the original validation rules. Timeouts never trigger this correction.
