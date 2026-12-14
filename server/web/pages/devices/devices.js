import { fetchDevices } from "./device-api.js";
import { createDeviceList } from "./device-list.js";
import { createPage } from "../../shared/app/page.js";

const REFRESH_MS = 10000;

function mountDevices(root, lifetime) {
  root.classList.add("devices-panel");
  const form = root.querySelector("#unlock");
  const input = root.querySelector("#key");
  const submit = form.querySelector("button");
  const lock = root.querySelector("#lock");
  const list = root.querySelector("#devices");
  const status = root.querySelector("#status");
  const template = root.querySelector("#device-template");
  const renderDevices = createDeviceList(list, template);
  let session;
  let timer;

  function showStatus(message, trace) {
    status.textContent = trace ? message + " Trace " + trace : message;
  }

  function reset(message = "", trace) {
    session?.controller.abort();
    session = undefined;
    clearTimeout(timer);
    renderDevices([]);
    form.hidden = false;
    lock.hidden = true;
    submit.disabled = false;
    showStatus(message, trace);
    input.focus();
  }

  async function refresh(current, unlocking = false) {
    try {
      const result = await fetchDevices(current.key, current.controller.signal);
      if (session !== current) return;
      if (result.locked) {
        reset(unlocking ? "The panel key was rejected." : "Panel access expired.", result.trace);
        return;
      }
      if (result.error) {
        if (unlocking) return reset(result.error, result.trace);
        showStatus(result.error, result.trace);
        renderDevices([]);
        return;
      }
      renderDevices(result.devices);
      form.hidden = true;
      lock.hidden = false;
      const count = result.devices.length;
      showStatus(count ? count + (count === 1 ? " device online" : " devices online") :
        "No devices connected.");
    } catch {
      if (session !== current) return;
      if (unlocking) return reset("Could not reach Spoon2.");
      renderDevices([]);
      showStatus("Connection interrupted. Retrying…");
    } finally {
      if (session === current) timer = setTimeout(() => refresh(current), REFRESH_MS);
    }
  }

  form.addEventListener("submit", event => {
    event.preventDefault();
    if (session) return;
    session = { key: input.value, controller: new AbortController() };
    input.value = "";
    submit.disabled = true;
    showStatus("Connecting…");
    void refresh(session, true);
  }, { signal: lifetime });
  lock.addEventListener("click", () => reset(), { signal: lifetime });
  window.addEventListener("pagehide", () => reset(), { signal: lifetime });
  lifetime.addEventListener("abort", () => {
    session?.controller.abort();
    session = undefined;
    clearTimeout(timer);
  }, { once: true });
}

export const devicesPage = createPage({
  title: "Devices",
  description: "Enter your panel key to view connected devices.",
  view: new URL("./view.html", import.meta.url),
  mount: mountDevices,
});
