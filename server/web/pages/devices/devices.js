import { fetchDevices, updateSession } from "./device-api.js";
import { mountEnrollment } from "./device-enrollment.js";
import { mountDeviceDetails } from "./device-details.js";
import { mountDownloads } from "./downloads.js";
import { createPage } from "../../shared/app/page.js";
import { createViewTransition } from "../../shared/motion/view-transition.js";

const REFRESH_MS = 2000;

function mountDevices(root, lifetime) {
  root.classList.add("devices-panel");
  const form = root.querySelector("#unlock");
  const list = root.querySelector("#devices");
  const heading = root.querySelector("#page-title");
  const header = heading.closest(".page-header");
  const motion = createViewTransition(lifetime);
  const transition = (outgoing, incoming, update) => motion.run(update, { outgoing, incoming, header });
  const input = root.querySelector("#key");
  const submit = form.querySelector("button");
  const lock = root.querySelector("#lock");
  const status = root.querySelector("#status");
  let session;
  let timer;
  let pending, snapshot;
  const setDownloads = mountDownloads(root, lifetime);
  const enrollment = mountEnrollment(root, lifetime, () => session, refresh);
  const details = mountDeviceDetails(root, lifetime, motion, visible => {
    enrollment.setAllowed(visible);
    setDownloads(visible);
    lock.hidden = !visible;
  });

  function showStatus(message, trace) {
    status.textContent = trace ? message + " Trace " + trace : message;
  }

  function stopRefresh() {
    pending?.abort();
    pending = undefined;
    clearTimeout(timer);
  }

  function showLocked() {
    stopRefresh();
    session?.controller.abort();
    session = snapshot = undefined;
    enrollment.close();
    details.reset();
    form.hidden = false;
  }

  function reset() {
    motion.cancel();
    showLocked();
  }

  async function refresh(animateEntry = false) {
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
      const showDevices = () => {
        session ??= { controller: new AbortController() };
        form.hidden = true;
        const next = JSON.stringify(result.devices);
        if (snapshot !== next) details.render(result.devices);
        snapshot = next;
        const count = result.devices.filter(device => device.online).length;
        showStatus(count ? count + (count === 1 ? " device online" : " devices online") : "No devices connected.");
        if (animateEntry) heading.focus({ preventScroll: true });
      };
      if (animateEntry && !form.hidden) {
        await transition(form, () => list.children.length ? list : status, showDevices);
      } else {
        showDevices();
      }
    } catch {
      if (!signal.aborted) showStatus("Connection interrupted. Retrying…");
    } finally {
      if (!signal.aborted) timer = setTimeout(refresh, document.hidden ? 15000 : REFRESH_MS);
    }
  }

  async function changeSession(action, password, button) {
    button.disabled = true;
    list.inert = true;
    stopRefresh();
    try {
      await updateSession(action, lifetime, password);
      if (lifetime.aborted) return;
      if (action === "close") {
        const outgoing = list.children.length ? list : status;
        await transition(outgoing, () => form, () => {
          showLocked();
          showStatus("");
          input.focus({ preventScroll: true });
        });
      } else {
        await refresh(true);
      }
    } catch (error) {
      if (!lifetime.aborted) showStatus(error.message);
      if (session && !lifetime.aborted) timer = setTimeout(refresh, REFRESH_MS);
    } finally {
      button.disabled = false;
      list.inert = false;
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
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && session && !list.inert) void refresh();
  }, listeners);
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
