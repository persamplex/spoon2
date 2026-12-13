# Spoon2 protocol v1

The extension opens a WSS connection to the configured endpoint. Use a valid TLS certificate and a random, high-entropy secret unique to the installation. The extension stores the secret locally in the Chrome profile and does not send the secret itself. In production, validate WebSocket Origin against the installed extension ID and close connections that fail authentication. Use UTF-8 JSON text messages, one object per frame.

## Authentication

1. On every connection, the server sends `{"type":"auth.challenge","version":1,"nonce":"<64 lowercase hex characters>"}`. Generate the nonce from 32 fresh cryptographically random bytes.
2. Spoon2 sends `{"type":"auth.response","proof":"<64 lowercase hex characters>"}`. The proof is HMAC-SHA-256 of the UTF-8 string `spoon2.v1:<nonce>` keyed with the UTF-8 bytes of the shared secret. Use the hex nonce as text and compare proofs in constant time.
3. After successful verification, the server sends `{"type":"auth.ok"}`. The server should close the socket promptly for a wrong or expired proof. The extension allows 10 seconds for connection and authentication together.

The server sends only authentication frames until authentication finishes. An authenticated socket is the scope of all session IDs.

## Sessions and requests

Bulk approval emits one `session.opened` message per successfully attached tab. Each session has its own ID and can be detached independently. Tab URLs and titles are not included in session messages.

| Direction | JSON example | Meaning |
| --- | --- | --- |
| Extension → server | `{"type":"session.opened","sessionId":"s"}` | User approved a tab and Chrome attached. |
| Server → extension | `{"type":"command","id":"r1","sessionId":"s","method":"Performance.getMetrics","params":{}}` | Run an allowed command on an approved tab. |
| Extension → server | `{"type":"response","id":"r1","result":{"metrics":[{"name":"Nodes","value":12}]}}` | Correlated success. |
| Extension → server | `{"type":"response","id":"r1","error":{"code":"SESSION_UNAVAILABLE"}}` | Correlated failure. |
| Extension → server | `{"type":"event","sessionId":"s","method":"Page.loadEventFired","params":{"timestamp":123}}` | Filtered CDP event. |
| Extension → server | `{"type":"session.closed","sessionId":"s","reason":"user"}` | The session ID is invalidated. |
| Extension → server | `{"type":"ping"}` | Heartbeat every 20 seconds. |
| Server → extension | `{"type":"pong"}` | Reply immediately to every ping. |

The server should use unique request IDs of 1–128 characters per connection. Only one command per session may run at a time. Commands on different approved sessions may run concurrently, and responses may arrive out of order. Frames sent to the extension may be at most 4,096 JavaScript UTF-16 code units. Invalid JSON, non-text frames and authenticated requests with invalid IDs close the connection.

Allowed commands are `Page.enable`, `Page.disable`, `Performance.enable`, `Performance.disable` and `Performance.getMetrics`. Omit `params` or send an empty object. Only selected numeric metrics and the page load and DOM-ready timestamps are forwarded. `Performance.metrics` includes the selected metrics and omits the timestamp label supplied by the page. Other events are discarded.

Error codes are `UNKNOWN_MESSAGE_TYPE`, `SESSION_UNAVAILABLE`, `METHOD_OR_PARAMS_DENIED`, `SESSION_BUSY` and `CDP_COMMAND_FAILED`. The extension sends code-only errors so that Chrome errors cannot disclose page content. Session closure reasons are `user`, `navigation`, `tab_closed`, `tab_replaced` and `debugger_detached`. Chrome may emit a detach event before a tab-close notification.

A missed heartbeat reply closes the socket on the next heartbeat tick. On connection loss the extension revokes all approvals and retries with exponential backoff up to 30 seconds. The server discards all session IDs when the socket closes. Spoon2 1.3 reattaches eligible tabs with new IDs after reconnecting if its switch is on. Older versions require fresh manual approval. Turning Spoon2 off disables automatic reconnect until the user turns it on again.

## Optional tab actions

Spoon2 sends `{"type":"capabilities","openTab":true}` after the user enables Spoon2 starting in 1.3, or enables grouped tabs separately in 1.2. Disabling it sends the same message with `false`. The server waits for a new capabilities message on every connection. The server may send `{"type":"tab.open","id":"r2","group":"تست"}`. The correlated result is `{"group":"تست","reused":false}` on first creation. Tab opening is limited to blank tabs with a short cooldown and is separate from the diagnostics session protocol.
