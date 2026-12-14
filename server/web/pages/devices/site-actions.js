import { parse } from "../../shared/vendor/acorn.js";
import { createNotificationCenter } from "../../shared/components/notifications/notifications.js";

const INPUT_BOX = "input-box";
const CHECK_DELAY = 450;

function actionFunction(source, kind) {
  const parameter = kind === INPUT_BOX ? "message" : "";
  return `async function spoonAction(${parameter}) {\n${source}\n}`;
}

function consoleTest(edit, source, message) {
  const origin = JSON.stringify(new URL(edit.url).origin);
  const argument = edit.kind === INPUT_BOX ? JSON.stringify(message) : "";
  return `(async () => {
  if (location.origin !== ${origin}) {
    console.warn("Spoon2: open the configured website first.");
    return;
  }
  try {
    const result = await (${actionFunction(source, edit.kind)})(${argument});
    console.info("Spoon2: action completed.", result);
  } catch (error) {
    console.error("Spoon2: action failed.", error);
  }
})();`;
}

export function mountSiteActions(root, lifetime, request, getSite) {
  const dialog = root.querySelector("#site-action-editor");
  const title = dialog.querySelector("h2");
  const form = dialog.querySelector("form");
  const source = form.elements.source;
  const message = form.elements.message;
  const lines = form.querySelector("[data-code-lines]");
  const copy = form.querySelector("[data-action-copy]");
  const save = form.querySelector("[type=submit]");
  const notify = createNotificationCenter(dialog);
  const options = { signal: lifetime };
  let edit;
  let timer;
  let dismiss;
  let ready = false;
  let previousResult;

  function report(text, type, duration) {
    dismiss?.();
    dismiss = notify(text, type, duration);
  }

  function setReady(value) {
    ready = value;
    source.disabled = message.disabled = copy.disabled = save.disabled = !value;
  }

  function syncLines() {
    const count = source.value.split("\n").length;
    lines.textContent = Array.from({length: count}, (_, index) => index + 1).join("\n");
    lines.scrollTop = source.scrollTop;
  }

  function validate(announce = false) {
    let result;
    if (source.value.trim()) {
      try {
        const wrapped = actionFunction(source.value, edit.kind);
        const { body } = parse(wrapped, { ecmaVersion: "latest" });
        if (body.length !== 1 || body[0].end !== wrapped.length) throw new SyntaxError();
        result = "valid";
      } catch (error) {
        const line = Math.max(1, Math.min(source.value.split("\n").length, (error.loc?.line ?? 2) - 1));
        result = "Syntax error near line " + line + ".";
      }
    }
    const invalid = Boolean(result && result !== "valid");
    source.setAttribute("aria-invalid", String(invalid));
    if (announce && result && result !== previousResult) {
      report(invalid ? result : "Syntax is valid.", invalid ? "error" : "success");
    }
    previousResult = result;
    return !invalid;
  }

  function reset() {
    clearTimeout(timer);
    dismiss?.();
    previousResult = undefined;
    edit = undefined;
  }

  async function open(button) {
    const current = { url: getSite(), kind: button.dataset.siteAction };
    if (!current.url || dialog.open) return;
    edit = current;
    title.textContent = button.textContent;
    form.reset();
    form.querySelector("[data-action-message]").hidden = current.kind !== INPUT_BOX;
    syncLines();
    setReady(false);
    dialog.showModal();
    report("Loading action…", "info", 0);
    try {
      const result = await request("site-action-get", current.url, {kind: current.kind});
      if (edit !== current || !dialog.open) return;
      dismiss?.();
      source.value = result.source;
      syncLines();
      validate();
      setReady(true);
      source.focus();
    } catch {
      if (edit === current) report("Could not load this action. Close and reopen it to retry.", "error");
    }
  }

  for (const button of root.querySelectorAll("[data-site-action]")) {
    button.addEventListener("click", () => void open(button), options);
  }
  dialog.querySelector("[data-action-close]").addEventListener("click", () => dialog.close(), options);
  dialog.addEventListener("close", () => { if (!dialog.open) reset(); }, options);
  source.addEventListener("scroll", () => { lines.scrollTop = source.scrollTop; }, options);
  source.addEventListener("input", () => {
    syncLines();
    clearTimeout(timer);
    timer = setTimeout(() => { if (edit && dialog.open) validate(true); }, CHECK_DELAY);
  }, options);

  copy.addEventListener("click", async () => {
    if (!ready || !edit || !validate(true)) return;
    if (!source.value.trim()) {
      report("Enter JavaScript to test first.", "warning");
      return;
    }
    const current = edit;
    try {
      await navigator.clipboard.writeText(consoleTest(current, source.value, message.value));
      if (edit === current) report("Copied. Paste into the website’s DevTools Console to test.", "success");
    } catch {
      if (edit === current) report("Could not copy the console test.", "error");
    }
  }, options);

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (!edit || !ready || !validate(true)) return;
    const current = edit;
    setReady(false);
    clearTimeout(timer);
    report("Saving…", "info", 0);
    try {
      await request("site-action-save", current.url, {kind: current.kind, source: source.value});
      if (edit === current) report("Saved.", "success");
    } catch {
      if (edit === current) report("Could not save this action. Try again.", "error");
    } finally {
      if (edit === current) setReady(true);
    }
  }, options);

  return () => {
    reset();
    if (dialog.open) dialog.close();
  };
}
