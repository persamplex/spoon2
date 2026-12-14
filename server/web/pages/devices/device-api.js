const REQUEST_TIMEOUT = 8000;
const endpoint = new URL("../api/devices", document.baseURI);

export async function fetchDevices(signal) {
  const response = await fetch(endpoint, {
    cache: "no-store",
    signal: AbortSignal.any([signal, AbortSignal.timeout(REQUEST_TIMEOUT)]),
  });
  const trace = response.headers.get("X-Trace-Id");
  if (response.status === 401) return { locked: true, trace };
  if (!response.ok) {
    const message = response.status === 503 ? "The panel password is not configured on the server." :
      "Could not load devices.";
    return { error: message, trace };
  }
  return response.json();
}

export async function updateSession(action, signal, password) {
  const endpoint = new URL("../api/panel-session", document.baseURI);
  const headers = { "X-Spoon2-Session": action };
  if (password !== undefined) headers.Authorization = "Bearer " + password;
  const response = await fetch(endpoint, { headers, cache: "no-store",
    signal: AbortSignal.any([signal, AbortSignal.timeout(REQUEST_TIMEOUT)]) });
  if (response.status === 401) throw new Error("Incorrect panel password.");
  if (response.status === 429) throw new Error("Too many attempts. Wait a moment and try again.");
  if (!response.ok) throw new Error("Could not update the panel session.");
}

export function manageDevice(fields, signal, timeoutMs = REQUEST_TIMEOUT, onProgress) {
  const url = new URL("../devices/ws", document.baseURI);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return new Promise((resolve, reject) => {
    const timeout = AbortSignal.any([signal, AbortSignal.timeout(timeoutMs)]);
    timeout.throwIfAborted();
    const socket = new WebSocket(url);
    const events = new AbortController();
    const options = { signal: events.signal };
    const done = (callback, value) => {
      events.abort();
      socket.close();
      callback(value);
    };
    const fail = () => done(reject, new Error("Device management unavailable."));
    timeout.addEventListener("abort", fail, options);
    for (const event of ["error", "close"]) socket.addEventListener(event, fail, options);
    socket.addEventListener("open", () => socket.send(JSON.stringify(fields)), options);
    socket.addEventListener("message", event => {
      try {
        const response = JSON.parse(event.data);
        if (response.progress) onProgress?.(response.progress);
        else done(resolve, response);
      } catch { fail(); }
    }, options);
  });
}
