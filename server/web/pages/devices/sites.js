import { mountLogs } from "./site-logs.js";
import { mountChoices } from "./site-choices.js";
import { mountRules } from "./site-rules.js";
import { mountSiteActions } from "./site-actions.js";
import { manageDevice } from "./device-api.js";
import { createCardList } from "../../shared/components/cards.js";

function website(value) {
  const raw = value.trim();
  const url = new URL(/^[a-z][\w+.-]*:/i.test(raw) ? raw : "https://" + raw);
  if (!["https:", "http:"].includes(url.protocol) || url.username || url.password ||
      url.href.length > 2048) throw new Error("Invalid URL");
  return url.href;
}

function tile(node, href) {
  const url = new URL(href);
  const icon = new Image(32, 32);
  icon.alt = "";
  icon.referrerPolicy = "no-referrer";
  icon.onerror = () => icon.replaceWith(url.hostname[0].toUpperCase());
  const source = new URL("/favicon.ico?size=32", url);
  source.protocol = "https:";
  icon.src = source.href;
  const label = document.createElement("small");
  label.textContent = url.host;
  node.classList.add("site-tile");
  node.title = href;
  node.replaceChildren(icon, label);
}

export function mountSites(root, lifetime, navigate) {
  const grid = root.querySelector(".device-boxes");
  const error = root.querySelector("#site-error");
  const form = root.querySelector("#site-editor");
  const input = form.querySelector("input");
  const status = form.querySelector("p");
  const preview = form.querySelector("#site-preview");
  const test = form.querySelector("#site-test");
  const save = root.querySelector("#site-save");
  const back = root.querySelector("#site-back");
  const settings = root.querySelector("#site-settings");
  const settingsTools = root.querySelector("#site-settings-tools");
  const settingsBack = root.querySelector("#site-settings-back");
  const address = settings.querySelector("[data-settings-url]");
  const buttons = new Map();
  const options = { signal: lifetime };
  const add = document.createElement("button");
  add.type = "button";
  add.className = "site-add";
  add.textContent = "+";
  add.setAttribute("aria-label", "Add site");
  const render = createCardList(grid, {
    key: url => url,
    create: () => document.createElement("li"),
    update(node, url) {
      if (node.childElementCount) return;
      if (!url) {
        node.append(add);
        return;
      }
      const button = document.createElement("button");
      button.type = "button";
      button.setAttribute("aria-label", `Settings for ${new URL(url).host}`);
      tile(button, url);
      button.addEventListener("click", () => navigate(url), options);
      buttons.set(url, button);
      node.append(button);
    },
  });
  let device, controller, tested;

  const showLogs = mountLogs(root, request);
  const showChoices = mountChoices(root, request);
  const showRules = mountRules(root, lifetime, request);
  const actions = mountSiteActions(root, lifetime, request);

  function reset() {
    actions.show("");
    controller?.abort();
    controller = new AbortController();
    tested = undefined;
    save.disabled = preview.hidden = true;
    input.disabled = test.disabled = back.disabled = false;
    status.textContent = "";
    preview.replaceChildren();
    form.reset();
  }

  async function request(action, url, fields = {}, timeoutMs, cancellation, onProgress) {
    const signals = [lifetime, controller.signal];
    if (cancellation) signals.push(cancellation);
    const signal = AbortSignal.any(signals);
    const result = await manageDevice({ action, id: device, url, ...fields }, signal, timeoutMs, onProgress);
    signal.throwIfAborted();
    if (result.error) throw Object.assign(new Error(result.error), {rule: result.rule});
    return result;
  }

  async function select(id) {
    if (id === device) return;
    device = id;
    reset();
    error.hidden = true;
    buttons.clear();
    render([]);
    if (!id) return;
    const signal = controller.signal;
    try {
      const result = await request("site-list");
      if (!signal.aborted) render([null, ...result.sites]);
    } catch {
      if (!signal.aborted) {
        error.textContent = "Could not load sites. Reopen this device to retry.";
        error.hidden = false;
      }
    }
  }

  add.addEventListener("click", () => navigate(""), options);
  back.addEventListener("click", () => navigate(null), options);
  settingsBack.addEventListener("click", () => navigate(null), options);
  input.addEventListener("input", () => {
    save.disabled = preview.hidden = true;
    tested = undefined;
    status.textContent = "";
  }, options);

  test.addEventListener("click", async () => {
    let url;
    try { url = website(input.value); }
    catch { status.textContent = "Enter a valid HTTP or HTTPS address."; return; }
    const signal = controller.signal;
    input.disabled = test.disabled = save.disabled = preview.hidden = true;
    tested = undefined;
    status.textContent = "Opening on this device…";
    try {
      await request("site-test", url);
      if (signal.aborted) return;
      tested = input.value = url;
      tile(preview, url);
      save.disabled = preview.hidden = false;
      status.textContent = "Site ready. Save to add it to this device.";
    } catch (e) {
      if (!signal.aborted) status.textContent = e.message === "offline" ? "Device offline. Connect it and try again." :
        e.message === "multiple_tabs" ? "Several tabs match this URL. Keep one open and retry." :
        e.message === "browser_busy" ? "Browser busy. Try again shortly." : "Could not confirm the tab opened.";
    } finally {
      if (!signal.aborted) input.disabled = test.disabled = false;
    }
  }, options);

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (!tested || save.disabled) return;
    const signal = controller.signal;
    input.disabled = save.disabled = test.disabled = back.disabled = true;
    try {
      const result = await request("site-save", tested);
      if (signal.aborted) return;
      navigate(null, () => render([null, ...result.sites]));
    } catch {
      if (signal.aborted) return;
      status.textContent = "Could not save. Try again.";
      input.disabled = save.disabled = test.disabled = back.disabled = false;
    }
  }, options);

  function show(view) {
    const editing = view === "";
    const configuring = Boolean(view);
    form.hidden = tools.hidden = !editing;
    settings.hidden = settingsTools.hidden = !configuring;
    address.textContent = view || "";
    actions.show(view || "");
    showLogs(view || "");
    showChoices(view || "");
    void showRules(view || "");
  }

  const tools = root.querySelector("#site-tools");
  return { select, reset, show, form, input, settings, buttonFor: url => buttons.get(url) ?? add };
}
