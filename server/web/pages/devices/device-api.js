const REQUEST_TIMEOUT = 8000;
const endpoint = new URL("../../../api/devices", import.meta.url);

export async function fetchDevices(key, signal) {
  const response = await fetch(endpoint, {
    headers: { Authorization: "Bearer " + key },
    cache: "no-store",
    signal: AbortSignal.any([signal, AbortSignal.timeout(REQUEST_TIMEOUT)]),
  });
  const trace = response.headers.get("X-Trace-Id");
  if (response.status === 401) return { locked: true, trace };
  if (!response.ok) {
    const message = response.status === 503 ? "The panel key is not configured on the server." :
      "Could not load devices.";
    return { error: message, trace };
  }
  return response.json();
}

export function manageDevice(key, fields, signal) {
  const url = new URL("../../../devices/ws", import.meta.url);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return new Promise((resolve, reject) => {
    const timeout = AbortSignal.any([signal, AbortSignal.timeout(REQUEST_TIMEOUT)]);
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
    socket.addEventListener("open", () => socket.send(JSON.stringify({ ...fields, key })), options);
    socket.addEventListener("message", event => {
      try { done(resolve, JSON.parse(event.data)); } catch { fail(); }
    }, options);
  });
}
