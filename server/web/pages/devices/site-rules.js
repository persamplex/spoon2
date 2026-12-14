import { createNotificationCenter } from "../../shared/components/notifications/notifications.js";
import { createCardList } from "../../shared/components/cards.js";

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
  return code + " · " + outcomes[outcome];
}

export function mountRules(root, lifetime, request) {
  const options = {signal: lifetime};
  const dialog = root.querySelector("#rule-editor");
  const form = dialog.querySelector("form");
  const {code, selector, reaction, confirmSignOut} = form.elements;
  function showWarning() {
    confirmSignOut.checked = false;
    confirmSignOut.required = reaction.value === "sign_out";
    confirmSignOut.closest("label").hidden = !confirmSignOut.required;
  }
  reaction.onchange = showWarning;
  const tile = root.querySelector("[data-error-handler]");
  const add = root.querySelector("[data-rule-add]");
  const test = form.querySelector("[data-rule-test]");
  const remove = form.querySelector("[data-rule-delete]");
  const save = form.querySelector("[type=submit]");
  const notify = createNotificationCenter(dialog);
  const list = root.querySelector("#site-rules");
  let current, editing, dismiss;

  const render = createCardList(list, {
    key: r => r.code,
    create: () => root.querySelector("#rule-template").content.firstElementChild.cloneNode(true),
    update(node, rule) {
      node.querySelector("strong").textContent = rule.code;
      node.querySelector("code").textContent = rule.selector;
      node.querySelector("small").textContent = reactions[rule.reaction];
      node.querySelector("button").onclick = () => open(rule);
    },
  });

  function paint(rules) {
    render(rules);
    tile.querySelector("span").textContent = rules.length ? rules.length + (rules.length === 1 ? " rule" : " rules") : "Add a rule";
    add.disabled = tile.disabled = false;
  }

  function open(rule) {
    editing = Boolean(rule);
    dialog.querySelector("h2").textContent = editing ? "Edit rule" : "Error handler";
    code.value = rule?.code ?? "";
    code.readOnly = editing;
    selector.value = rule?.selector ?? "";
    reaction.value = rule?.reaction ?? "report";
    showWarning();
    remove.hidden = !editing;
    remove.textContent = "Delete";
    dialog.showModal();
    (editing ? selector : code).focus();
  }

  async function submit(action) {
    const view = current;
    if (action !== "rule-delete") {
      if (!selector.reportValidity()) return;
      try { document.createDocumentFragment().querySelector(selector.value.trim()); }
      catch { return notify("Invalid CSS selector.", "error"); }
    }
    const fields = {code: code.value.trim(), selector: selector.value.trim(), reaction: reaction.value, edit: editing,
      confirmSignOut: confirmSignOut.checked};
    save.disabled = test.disabled = remove.disabled = true;
    dismiss?.();
    try {
      const result = await request(action, view.url, fields);
      if (current !== view) return;
      if (result.rules) {
        paint(result.rules);
        dialog.close();
      } else {
        dismiss = notify(result.visible ? "Visible match found." : "No visible match right now.",
          result.visible ? "success" : "info");
      }
    } catch (error) {
      if (current === view) dismiss = notify(({
        duplicate_code: "This code already exists. Edit its rule instead.",
        invalid_selector: "Invalid CSS selector.", rule_limit: "Maximum 20 rules per site.",
        offline: "Connect this device to test.", tab_missing: "Open the saved site to test.",
        multiple_tabs: "Keep one matching tab open.", browser_busy: "Browser busy. Try again shortly.",
      })[error.message] ?? "Could not complete the request. Try again.", "error");
    } finally {
      if (current === view) save.disabled = test.disabled = remove.disabled = false;
    }
  }

  for (const button of [tile, add]) button.addEventListener("click", () => open(), options);
  dialog.querySelector("[data-rule-close]").onclick = () => dialog.close();
  dialog.onclose = () => dismiss?.();
  test.onclick = () => submit("rule-test");
  remove.onclick = () => {
    if (remove.textContent === "Delete") remove.textContent = "Confirm delete";
    else void submit("rule-delete");
  };
  form.onsubmit = event => { event.preventDefault(); void submit("rule-save"); };

  return async url => {
    if ((current?.url ?? "") === url) return;
    if (dialog.open) dialog.close();
    const view = current = url ? {url} : null;
    render([]);
    if (!view) return;
    save.disabled = test.disabled = remove.disabled = false;
    add.disabled = tile.disabled = true;
    tile.querySelector("span").textContent = "Loading…";
    try {
      const {rules} = await request("rule-list", url);
      if (current === view) paint(rules);
    } catch {
      if (current === view) tile.querySelector("span").textContent = "Reopen site to retry";
    }
  };
}
