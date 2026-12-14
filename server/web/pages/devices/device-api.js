const endpoint = new URL("../../../api/devices", import.meta.url);

export async function fetchDevices(key, signal) {
  const response = await fetch(endpoint, {
    headers: { Authorization: "Bearer " + key },
    cache: "no-store",
    signal: AbortSignal.any([signal, AbortSignal.timeout(8000)]),
  });
  const trace = response.headers.get("X-Trace-Id");
  if (response.status === 401) return { locked: true, trace };
  if (!response.ok) {
    const message = response.status === 503 ? "The panel key is not configured on the server." :
      "Could not load devices.";
    return { error: message, trace };
  }
  return await response.json();
}

export function manageDevice(key, fields, signal) {
  const url = new URL("../../../devices/ws", import.meta.url);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return new Promise((resolve, reject) => {
    const socket = new WebSocket(url);
    const timeout = AbortSignal.any([signal, AbortSignal.timeout(8000)]);
    const done = (callback, value) => {
      timeout.removeEventListener("abort", fail);
      socket.close();
      callback(value);
    };
    const fail = () => done(reject, new Error("Device management unavailable."));
    if (timeout.aborted) return fail();
    timeout.addEventListener("abort", fail, { once: true });
    socket.addEventListener("open", () => socket.send(JSON.stringify({ ...fields, key })));
    socket.addEventListener("error", fail, { once: true });
    socket.addEventListener("close", fail, { once: true });
    socket.addEventListener("message", event => {
      try { done(resolve, JSON.parse(event.data)); } catch { fail(); }
    }, { once: true });
  });
}
