import { parse } from "../../shared/vendor/acorn.js";
import { createNotificationCenter } from "../../shared/components/notifications/notifications.js";

const INPUT_BOX = "input-box";
const CHECK_DELAY = 450;

const GUIDE = {
  "input-box": ["Choose the text field that accepts message.", '[data-testid="composer-input"]'],
  "send-button": ["Choose the control that sends the entered text.", 'button[aria-label="Send"]'],
  "answer-box": ["Choose the element containing only the answer text.", '[data-testid="assistant-answer"]:last-child'],
};

const TEST_ERRORS = {
  offline: "Connect this device and try again.",
  browser_busy: "The browser is busy. Try again shortly.",
  tab_missing: "Open the saved website URL on this device.",
  multiple_tabs: "Close duplicate tabs for the configured URL and retry.",
  wrong_tab: "The tab navigated away from the configured URL.",
  invalid_selector: "Enter a valid CSS selector.",
  ambiguous_selector: "The selector matches more than one element.",
  element_missing: "No element matches this selector.",
  element_unavailable: "The matching element is hidden or unsuitable for this action.",
};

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
  const selector = form.elements.selector;
  const help = form.querySelector("[data-action-help]");
  const guide = form.querySelector("#site-action-help");
  const test = form.querySelector("[data-action-test]");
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
    source.disabled = message.disabled = selector.disabled = copy.disabled = save.disabled = test.disabled = !value;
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
    guide.hidden = true;
    help.setAttribute("aria-expanded", "false");
    const [instructions, example] = GUIDE[current.kind];
    guide.querySelector("[data-action-instructions]").textContent = instructions;
    guide.querySelector("[data-action-example]").textContent = selector.placeholder = example;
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
      selector.value = result.selector ?? "";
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

  help.addEventListener("click", () => {
    guide.hidden = !guide.hidden;
    help.setAttribute("aria-expanded", String(!guide.hidden));
  }, options);

  test.addEventListener("click", async () => {
    if (!ready || !edit) return;
    if (!selector.value.trim()) {
      report("Enter a CSS selector first.", "warning");
      selector.focus();
      return;
    }
    const current = edit;
    setReady(false);
    report("Checking the configured browser tab…", "info", 0);
    try {
      await request("site-action-check", current.url, {kind: current.kind, selector: selector.value.trim()});
      if (edit === current) report("Browser test passed. One matching element found.", "success");
    } catch (error) {
      if (edit === current) report(TEST_ERRORS[error.message] ?? "Could not check the browser tab.", "error");
    } finally {
      if (edit === current) setReady(true);
    }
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
      await request("site-action-save", current.url, {kind: current.kind, source: source.value, selector: selector.value.trim()});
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
