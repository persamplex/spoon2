import { fetchDevices } from "./device-api.js";
import { mountEnrollment } from "./device-enrollment.js";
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
  const accessNote = root.querySelector("#access-note");
  const status = root.querySelector("#status");
  const template = root.querySelector("#device-template");
  const renderDevices = createDeviceList(list, template);
  let session;
  let timer;
  const enrollment = mountEnrollment(root, lifetime, () => session, refresh);

  function showStatus(message, trace) {
    status.textContent = trace ? message + " Trace " + trace : message;
  }

  function stopSession() {
    session?.controller.abort();
    session = undefined;
    clearTimeout(timer);
  }

  function reset(message = "", trace) {
    stopSession();
    enrollment.close();
    enrollment.setAllowed(false);
    renderDevices([]);
    form.hidden = false;
    lock.hidden = true;
    accessNote.hidden = true;
    submit.disabled = false;
    showStatus(message, trace);
    input.focus();
  }

  function unavailable(message, trace, unlocking) {
    if (unlocking) return reset(message, trace);
    renderDevices([]);
    showStatus(message, trace);
  }

  async function refresh(current, unlocking = false) {
    clearTimeout(timer);
    const request = Symbol();
    current.request = request;
    const active = () => session === current && current.request === request;
    try {
      const result = await fetchDevices(current.key, current.controller.signal);
      if (!active()) return;
      if (result.locked) {
        return reset(unlocking ? "The panel key was rejected." : "Panel access expired.", result.trace);
      }
      if (result.error) return unavailable(result.error, result.trace, unlocking);
      current.canManage = result.can_manage;
      enrollment.setAllowed(current.canManage);
      renderDevices(result.devices, current.canManage);
      form.hidden = true;
      lock.hidden = false;
      lock.textContent = current.canManage ? "Lock panel" : "Switch key";
      accessNote.hidden = current.canManage;
      const count = result.devices.filter(device => device.online).length;
      showStatus(count ? count + (count === 1 ? " device online" : " devices online") :
        "No devices connected.");
    } catch {
      if (active()) {
        const message = unlocking ? "Could not reach Spoon2." : "Connection interrupted. Retrying…";
        unavailable(message, null, unlocking);
      }
    } finally {
      if (active()) timer = setTimeout(() => refresh(current), REFRESH_MS);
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
  lifetime.addEventListener("abort", stopSession, { once: true });
}

export const devicesPage = createPage({
  title: "Devices",
  description: "Use your panel key to view devices or your device admin key to manage them.",
  view: new URL("./view.html", import.meta.url),
  mount: mountDevices,
});
