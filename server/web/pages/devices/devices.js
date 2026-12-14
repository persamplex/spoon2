import { fetchDevices, updateSession } from "./device-api.js";
import { mountEnrollment } from "./device-enrollment.js";
import { createDeviceList } from "./device-list.js";
import { mountDownloads } from "./downloads.js";
import { createPage } from "../../shared/app/page.js";

const REFRESH_MS = 2000;

function mountDevices(root, lifetime) {
  root.classList.add("devices-panel");
  const form = root.querySelector("#unlock");
  const input = root.querySelector("#key");
  const submit = form.querySelector("button");
  const lock = root.querySelector("#lock");
  const status = root.querySelector("#status");
  const render = createDeviceList(root.querySelector("#devices"), root.querySelector("#device-template"));
  let session;
  let timer;
  let pending;
  const setDownloads = mountDownloads(root, lifetime);
  const enrollment = mountEnrollment(root, lifetime, () => session, refresh);

  function showStatus(message, trace) {
    status.textContent = trace ? message + " Trace " + trace : message;
  }

  function stopRefresh() {
    pending?.abort();
    pending = undefined;
    clearTimeout(timer);
  }

  function reset() {
    stopRefresh();
    session?.controller.abort();
    session = undefined;
    enrollment.close();
    enrollment.setAllowed(false);
    setDownloads(false);
    render([]);
    form.hidden = false;
    lock.hidden = true;
  }

  async function refresh() {
    stopRefresh();
    const request = new AbortController();
    pending = request;
    const signal = AbortSignal.any([lifetime, request.signal]);
    try {
      const result = await fetchDevices(signal);
      if (signal.aborted) return;
      if (result.locked) {
        const expired = Boolean(session);
        reset();
        showStatus(expired ? "Panel session expired. Sign in again." : "", expired ? result.trace : null);
        return;
      }
      if (result.error) {
        showStatus(result.error, result.trace);
        return;
      }
      session ??= { controller: new AbortController() };
      enrollment.setAllowed(true);
      setDownloads(true);
      form.hidden = true;
      lock.hidden = false;
      render(result.devices);
      const count = result.devices.filter(device => device.online).length;
      showStatus(count ? count + (count === 1 ? " device online" : " devices online") : "No devices connected.");
    } catch {
      if (!signal.aborted) showStatus("Connection interrupted. Retrying…");
    } finally {
      if (!signal.aborted) timer = setTimeout(refresh, REFRESH_MS);
    }
  }

  async function changeSession(action, password, button) {
    button.disabled = true;
    stopRefresh();
    try {
      await updateSession(action, lifetime, password);
      if (lifetime.aborted) return;
      if (action === "close") {
        reset();
        showStatus("");
        input.focus();
      } else {
        await refresh();
      }
    } catch (error) {
      if (!lifetime.aborted) showStatus(error.message);
      if (session && !lifetime.aborted) timer = setTimeout(refresh, REFRESH_MS);
    } finally {
      button.disabled = false;
    }
  }

  const listeners = { signal: lifetime };
  form.addEventListener("submit", event => {
    event.preventDefault();
    const password = input.value;
    input.value = "";
    void changeSession("open", password, submit);
  }, listeners);
  lock.addEventListener("click", () => void changeSession("close", undefined, lock), listeners);
  window.addEventListener("pagehide", enrollment.close, listeners);
  lifetime.addEventListener("abort", reset, { once: true });
  void refresh();
}

export const devicesPage = createPage({
  title: "Devices",
  description: "Enter the panel password to manage your devices.",
  view: new URL("./view.html", import.meta.url),
  mount: mountDevices,
});
