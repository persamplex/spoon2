import { mountHome } from "../home/home.js";
import { breadcrumbs } from "../../shared/components/breadcrumbs.js";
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
  const onlineCount = root.querySelector("[data-online-count]");
  let session;
  let timer;
  let pending, snapshot, section;
  let devices = [];
  const trail = breadcrumbs(document.querySelector(".crumbs"));
  const home = mountHome(root, lifetime, trail, navigate);
  const setDownloads = mountDownloads(root, lifetime);
  const enrollment = mountEnrollment(root, lifetime, () => session, refresh);
  const details = mountDeviceDetails(root, lifetime, motion, trail, visible => {
    enrollment.setAllowed(visible);
    setDownloads(visible);
    lock.hidden = !visible;
  });

  function surface() {
    return section === "devices" ? details.surface() : root.querySelector("#" + section);
  }

  function display(next) {
    details.reset();
    section = next;
    form.hidden = true;
    home.show(section, devices);
    status.hidden = section !== "devices";
    if (section === "devices") details.render(devices);
    else lock.hidden = false;
    heading.focus({preventScroll:true});
  }

  function navigate(next) {
    if (!session || lock.disabled || (next === section && surface() === root.querySelector("#" + next))) return;
    const previous = section;
    const shortcut = id => root.querySelector('#home a[href="#' + id + '"]');
    void motion.run(() => {
      display(next);
      if (next === "home") shortcut(previous)?.focus({ preventScroll: true });
    }, {
      outgoing: surface(), incoming: surface, header,
      direction: home.direction(previous, next) || -1,
      source: previous === "home" ? shortcut(next) : surface(),
      destination: () => next === "home" ? shortcut(previous) : surface(),
    });
  }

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
    session = snapshot = section = undefined;
    devices = [];
    home.show(null);
    status.hidden = false;
    enrollment.close();
    details.reset();
    heading.textContent = "Spoon2";
    document.title = "Unlock · Spoon2";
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
      devices = result.devices;
      const next = JSON.stringify(devices);
      const count = devices.filter(device => device.online).length;
      onlineCount.textContent = count + " online";
      onlineCount.classList.toggle("online", count > 0);
      showStatus(count ? count + (count === 1 ? " device online" : " devices online") : "No devices connected.");
      if (!session) {
        const enter = () => {
          session = {controller:new AbortController()};
          display(home.route());
        };
        if (animateEntry) await transition(form, surface, enter);
        else enter();
      } else if (section === "devices" && snapshot !== next) {
        details.render(devices);
      }
      snapshot = next;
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
        const outgoing = surface();
        history.replaceState(null, "", location.pathname + location.search);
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
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !session || lock.disabled || event.defaultPrevented ||
        event.isComposing || event.target.closest("input,textarea,select,[contenteditable]") ||
        root.querySelector("dialog[open]")) return;
    if (section === "devices" && details.surface() !== list) details.back();
    else if (section !== "home") location.hash = "home";
  }, listeners);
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

export const panelPage = createPage({
  title: "Spoon2",
  description: "Enter the panel password to manage your devices.",
  view: new URL("./view.html", import.meta.url),
  mount: mountDevices,
});
