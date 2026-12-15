import { mountDetection } from "./ai-detection.js";
import { createNotificationCenter } from "../../shared/components/notifications/notifications.js";
import { createCardList } from "../../shared/components/cards.js";

import { enableOrdering } from "./rule-order.js";

const key = item => (item.system ? "system:" : "css:") + item.code;
const reactions = {
  report: "Report only",
  sign_out: "Clear cookies & sign out",
  reload: "Reload page",
  clear_reload: "Clear site cache & reload",
};
const outcomes = {
  reported: "Chat stopped.",
  sign_out: "Sign-in data cleared. Reload requested.",
  reload: "Reload requested.",
  clear_reload: "Site cache cleared. Reload requested.",
  recovery_failed: "Recovery could not be confirmed.",
  cooldown: "Reload paused to prevent a loop.",
};

export function ruleMessage({code, outcome}) {
  const labels = {no_reply:"No reply", device_offline:"Device offline", site_unavailable:"Site unavailable"};
  return (Object.hasOwn(labels, code) ? labels[code] : code) + " · " + outcomes[outcome];
}

function editor(root, id) {
  const dialog = root.querySelector(id);
  const form = dialog.querySelector("form");
  const close = dialog.querySelector("[data-close-editor]");
  const remove = form.querySelector("[data-rule-delete]");
  const notify = createNotificationCenter(dialog);
  close.onclick = () => dialog.close();
  return {dialog, form, close, remove, notify, title:dialog.querySelector("h2")};
}

export function mountRules(root, lifetime, request) {
  const errors = editor(root, "#error-editor");
  const rules = editor(root, "#rule-editor");
  const library = errors.dialog.querySelector("[data-error-library]");
  const warning = errors.form.querySelector("[data-delete-warning]");
  const {code:name, selector} = errors.form.elements;
  const {code:choice, reaction, confirmSignOut} = rules.form.elements;
  const tile = root.querySelector("[data-error-handler]");
  const add = root.querySelector("[data-rule-add]");
  let current, previous, editing, unassigned, linked, system;
  const hasRule = code => current.rules.some(rule => !rule.system && rule.code === code);

  function cards(list, open) {
    return createCardList(list, {
      key,
      create: () => root.querySelector("#rule-template").content.firstElementChild.cloneNode(true),
      update(node, item) {
        node.querySelector("strong").textContent = item.label || item.code;
        node.querySelector("code").textContent = item.selector || "";
        node.querySelector("small").textContent = item.reaction ? reactions[item.reaction] :
          hasRule(item.code) ? "Linked" : "No rule";
        node.querySelector(".card").onclick = () => { if (!current.busy) open(item); };
        if (item.reaction) handle(node, item.label || item.code);
      },
    });
  }
  const renderErrors = cards(library.querySelector("ul"), openError);
  const list = root.querySelector("#site-rules");
  const renderRules = cards(list, openRule);
  const notify = createNotificationCenter();
  const handle = enableOrdering(list, async (from, to) => {
    const view = current;
    if (!view || view.busy) return;
    const next = [...view.rules];
    next.splice(to, 0, ...next.splice(from, 1));
    renderRules(next);
    view.busy = add.disabled = tile.disabled = true;
    try {
      const result = await request("rule-order", view.url, {order:next.map(key)});
      if (current === view) paint(result);
    } catch {
      if (current === view) {
        renderRules(view.rules);
        notify("Could not save priority. Reopen this site to refresh.", "error");
      }
    } finally {
      view.busy = false;
      if (current === view) {
        tile.disabled = false;
        add.disabled = !unassigned.length;
      }
    }
  });

  function paint(config) {
    if (config.system) current.catalog = config.system.map(item => ({...item, system:true}));
    current.rules = config.rules.map(rule => rule.system
      ? {...current.catalog.find(item => item.code === rule.code), ...rule} : rule);
    const used = new Set(current.rules.map(key));
    unassigned = [...config.errors, ...current.catalog].filter(item => !used.has(key(item)));
    renderErrors(config.errors);
    renderRules(current.rules);
    const count = config.errors.length;
    tile.querySelector("span").textContent = count + (count === 1 ? " error" : " errors");
    tile.disabled = false;
    add.disabled = !unassigned.length;
    library.querySelector("[data-errors-empty]").hidden = Boolean(count);
    const hint = root.querySelector("[data-rules-empty]");
    hint.hidden = Boolean(config.rules.length);
  }

  function showLibrary() {
    library.hidden = false;
    errors.form.hidden = true;
    errors.title.textContent = "Error handler";
    errors.close.textContent = "Close";
    errors.close.onclick = () => errors.dialog.close();
    if (!errors.dialog.open) errors.dialog.showModal();
    errors.dialog.scrollTop = 0;
  }

  function openError(item) {
    previous = item?.code;
    linked = hasRule(previous);
    name.value = previous || "";
    selector.value = item?.selector || "";
    library.hidden = true;
    errors.form.hidden = false;
    errors.title.textContent = item ? "Edit error" : "Add error";
    errors.close.textContent = "Back";
    errors.close.onclick = showLibrary;
    errors.remove.hidden = !item;
    errors.remove.textContent = "Delete";
    warning.hidden = true;
    name.focus();
  }

  function showWarning() {
    confirmSignOut.checked = false;
    confirmSignOut.required = reaction.value === "sign_out";
    confirmSignOut.closest("label").hidden = !confirmSignOut.required;
  }

  function openRule(item) {
    editing = Boolean(item);
    const items = editing ? [item] : unassigned;
    choice.replaceChildren(...items.map(error => new Option(error.label || error.code, error.code)));
    choice.disabled = editing;
    choice.onchange = () => {
      const selected = items[choice.selectedIndex];
      system = Boolean(selected.system);
      const hint = rules.form.querySelector("[data-system-hint]");
      hint.hidden = !system;
      hint.textContent = selected.description || "";
      rules.form.querySelector("[data-custom-hint]").hidden = system;
      rules.form.querySelector("[data-reaction-label]").textContent = system ? "When detected" : "When visible";
      const allowed = selected.allowed || Object.keys(reactions);
      reaction.replaceChildren(...allowed.map(key => new Option(reactions[key], key)));
      reaction.value = selected.reaction || "report";
      showWarning();
    };
    choice.onchange();
    rules.title.textContent = editing ? "Edit rule" : "Add rule";
    rules.remove.hidden = !editing;
    rules.remove.textContent = "Delete";
    rules.dialog.showModal();
  }

  async function submit(ui, action, fields) {
    const view = current;
    if (view.busy) return;
    if (action === "error-save" || action === "rule-test") {
      if (!selector.reportValidity()) return;
      try { document.createDocumentFragment().querySelector(selector.value.trim()); }
      catch { return ui.notify("Invalid CSS selector.", "error"); }
    }
    const buttons = ui.dialog.querySelectorAll("button:not(.notice-close)");
    view.busy = true;
    buttons.forEach(button => button.disabled = true);
    try {
      const result = await request(action, view.url, fields);
      if (current !== view) return;
      if (action === "rule-test") {
        ui.notify(result.visible ? "Visible match found." : "No visible match right now.", result.visible ? "success" : "info");
        return;
      }
      paint(result);
      if (ui === errors) showLibrary();
      else ui.dialog.close();
    } catch (error) {
      if (current === view) ui.notify(({
        duplicate_code: "This name is already in use.", invalid_code: "Enter a valid error name.",
        invalid_selector: "Invalid CSS selector.", error_limit: "Maximum 20 errors per site.",
        offline: "Connect this device to test.", tab_missing: "Open the saved site to test.",
        multiple_tabs: "Keep one matching tab open.", browser_busy: "Browser busy. Try again shortly.",
      })[error.message] || "Could not complete the request. Reopen this site and try again.", "error");
    } finally {
      view.busy = false;
      buttons.forEach(button => button.disabled = false);
    }
  }

  tile.onclick = showLibrary;
  add.onclick = () => openRule();
  mountDetection(errors.dialog, request, () => ({url:current?.url, kind:"error"}), result => {
    openError();
    selector.value = result.selector;
    errors.notify("Selector found. Name and test the error before saving.", "success");
  }, errors.notify);
  library.querySelector("[data-add-error]").onclick = () => openError();
  reaction.onchange = showWarning;
  errors.form.querySelector("[data-rule-test]").onclick = () => submit(errors, "rule-test", {selector:selector.value.trim()});
  errors.form.onsubmit = event => {
    event.preventDefault();
    void submit(errors, "error-save", {code:name.value.trim(), selector:selector.value.trim(), previous});
  };
  rules.form.onsubmit = event => {
    event.preventDefault();
    void submit(rules, system ? "rule-system-save" : "rule-save", {code:choice.value, reaction:reaction.value, edit:editing, confirmSignOut:confirmSignOut.checked});
  };
  for (const ui of [errors, rules]) {
    ui.dialog.oncancel = event => { if (current?.busy) event.preventDefault(); };
    ui.remove.onclick = () => {
      if (ui.remove.textContent === "Delete") {
        ui.remove.textContent = "Confirm delete";
        warning.hidden = ui !== errors || !linked;
        warning.textContent = "Deleting this error also deletes its linked rule.";
      } else if (ui === errors) void submit(ui, "error-delete", {code:previous, cascade:linked});
      else void submit(ui, "rule-delete", {code:choice.value, system});
    };
  }

  return async url => {
    if ((current?.url ?? "") === url) return;
    for (const ui of [errors, rules]) ui.dialog.close();
    const view = current = url ? {url} : null;
    renderRules([]);
    renderErrors([]);
    if (!view) return;
    add.disabled = tile.disabled = true;
    tile.querySelector("span").textContent = "Loading…";
    try {
      const result = await request("rule-list", url);
      if (current === view) paint(result);
    } catch {
      if (current === view) tile.querySelector("span").textContent = "Reopen site to retry";
    }
  };
}
