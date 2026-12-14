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
