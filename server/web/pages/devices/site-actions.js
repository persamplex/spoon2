import { mountDetection } from "./ai-detection.js";
import { ruleMessage } from "./site-rules.js";
import { createNotificationCenter } from "../../shared/components/notifications/notifications.js";

const ERRORS = {
  missing_input: "No single chat editor found. Sign in or use Learn manually.",
  "missing_send-button": "No clear Send control. Use Learn manually and click Send once.",
  no_reply: "No new reply arrived within 28 seconds.",
  site_unavailable: "The browser could not load the website.",
  offline: "Connect this device and try again.",
  browser_busy: "The browser is busy. Try again shortly.",
  site_not_ready: "The website did not load at the saved URL. Check for a sign-in or redirect.",
  tab_missing: "Open the saved website URL on this device.",
  multiple_tabs: "Close duplicate tabs for the configured URL and retry.",
  wrong_tab: "The selected tab moved to a different website. Run Auto Detect again.",
  invalid_selector: "Enter a valid CSS selector.",
  ambiguous_selector: "The selector matches more than one element.",
  element_missing: "No element matches this selector.",
  element_unavailable: "The matching element is hidden or unsuitable for this action.",
  input_failed: "The editor did not accept the test message. Nothing was sent.",
  input_not_empty: "Clear the website’s input box before the final test.",
  checks_required: "Run each element test again before the final test.",
  answer_not_verified: "The answer did not match the test number in time.",
};

export function mountSiteActions(root, lifetime, request) {
  const tile = root.querySelector("[data-site-action]");
  const verification = tile.querySelector("[data-action-verification]");
  const dialog = root.querySelector("#site-action-editor");
  const form = dialog.querySelector("form");
  const close = form.querySelector("[data-action-close]");
  const help = form.querySelector("[data-action-help]");
  const guide = form.querySelector("#site-action-help");
  const learn = form.querySelector("[data-action-learn]");
  const manual = document.createElement("button");
  manual.type = "button";
  manual.textContent = "Learn manually";
  manual.hidden = true;
  learn.after(manual);
  learn.title = "Detect and verify with one numeric message";
  const instructions = form.querySelector("[data-action-instructions]");
  const final = form.querySelector("[type=submit]");
  const fields = [...form.querySelectorAll("[data-action-field]")].map(row => ({
    row, kind: row.dataset.actionField, input: row.querySelector("input"),
    button: row.querySelector("button"), status: row.querySelector("small"),
  }));
  const notify = createNotificationCenter(dialog);
  const options = { signal: lifetime };
  let view;
  let dismiss;

  function report(text, type, duration) {
    dismiss?.();
    dismiss = notify(text, type, duration);
  }

  function paint() {
    const ready = view?.loaded && !view.busy;
    const verified = view?.verified && fields.every(field => field.input.value.trim() === field.saved);
    tile.toggleAttribute("data-verified", Boolean(verified));
    const readyForTest = fields.every(field => field.proof);
    const saved = fields.every(field => field.saved && field.saved === field.input.value.trim());
    verification.textContent = verified ? "Verified" : readyForTest ? "Ready for final test" :
      saved ? "Selectors saved" : "Not verified";
    for (const field of fields) {
      field.input.disabled = !ready;
      field.button.disabled = !ready || !field.input.value.trim();
      field.row.toggleAttribute("data-passed", Boolean(field.proof));
    }
    form.querySelector("[data-ai-detect]").disabled = !ready;
    final.disabled = !ready || fields.some(field => !field.proof);
    close.disabled = Boolean(view?.runningFinal);
    manual.hidden = !ready || !view?.fallback;
    learn.disabled = !view?.learning && !ready;
    learn.querySelector("span").textContent = view?.learning ? "Stop detection" : "Auto Detect";
  }

  mountDetection(dialog, request, () => ({url:view?.url, kind:"chat"}), result => {
    clearProofs();
    let passed = 0;
    for (const field of fields) {
      const selector = result.selectors[field.kind];
      if (selector) field.input.value = selector;
      field.proof = result.proofs[field.kind];
      if (field.proof) passed++;
      field.status.textContent = field.proof ? "AI · Passed" : selector ? "Review and test" : "Not detected";
    }
    view.fallback = passed !== fields.length;
    paint();
    report(view.fallback ? "Review the remaining fields and test them manually." :
      "All controls passed. Run the final test to verify and save.", view.fallback ? "warning" : "success");
  }, report);

  function clearProofs() {
    for (const field of fields) {
      field.proof = undefined;
      field.status.textContent = "";
    }
  }

  async function load(current) {
    if (current.loading) return;
    current.loading = true;
    try {
      const result = await request("site-flow-get", current.url);
      if (view !== current) return;
      current.loaded = true;
      current.verified = result.verified;
      for (const field of fields) {
        field.input.value = field.saved = result.selectors[field.kind] ?? "";
      }
    } catch {
      if (view === current && dialog.open) report("Could not load the selectors. Reopen to retry.", "error");
    } finally {
      current.loading = false;
      if (view === current) paint();
    }
  }

  function openEditor() {
    if (!view || dialog.open) return;
    guide.hidden = true;
    help.setAttribute("aria-expanded", "false");
    dialog.showModal();
    if (!view.loaded) void load(view);
  }

  tile.addEventListener("click", openEditor, options);
  close.addEventListener("click", () => dialog.close(), options);
  dialog.addEventListener("cancel", event => { if (view?.runningFinal) event.preventDefault(); }, options);
  dialog.addEventListener("close", () => {
    if (dialog.open) return;
    view?.learning?.abort();
    dismiss?.();
  }, options);
  help.addEventListener("click", () => {
    guide.hidden = !guide.hidden;
    help.setAttribute("aria-expanded", String(!guide.hidden));
  }, options);

  async function startDetection(automatic = true) {
    if (view?.learning) {
      view.learning.abort();
      dismiss?.();
      return;
    }
    if (learn.disabled || !view) return;
    const current = view;
    const operation = new AbortController();
    current.learning = operation;
    current.busy = true;
    paint();
    instructions.hidden = false;
    instructions.textContent = "Opening the website on the connected device…";
    function onProgress(progress) {
      if (view !== current || operation.signal.aborted) return;
      if (progress === "auto_detect_sent") {
        instructions.textContent = "Number sent. Waiting for the website’s reply…";
      } else if (progress === "auto_detect_checking") {
        instructions.textContent = "Reply received. Checking the answer…";
      } else if (progress === "auto_detect_ready") {
        instructions.textContent = automatic ? "Finding the editor and Send button…" : "Switch to the website on the connected device. Type a message, click Send, and wait for the reply. Auto Detect listens for up to 45 seconds.";
      }
    }
    try {
      const result = await request("site-flow-learn", current.url, {automatic}, 70000, operation.signal, onProgress);
      if (view !== current || operation.signal.aborted) return;
      clearProofs();
      const missing = [];
      for (const field of fields) {
        const selector = result.selectors[field.kind];
        const proof = result.proofs[field.kind];
        if (!selector || !proof) {
          field.status.textContent = "Not detected";
          missing.push(field.kind.replace("-", " "));
          continue;
        }
        field.input.value = selector;
        if (result.saved) field.saved = selector;
        field.proof = proof;
        field.status.textContent = "Detected · Passed";
      }
      if (result.saved) {
        current.verified = result.verified;
        current.fallback = false;
        report(result.verified ? "Chat verified and saved." : "Selectors detected and saved. Ready for the final test.", "success");
      }
      else if (missing.length < fields.length) report(`Not detected: ${missing.join(", ")}. Retry or test these fields manually.`, "warning");
      else report("No elements detected. Try again and click the send button when replying.", "warning");
    } catch (error) {
      if (automatic && !operation.signal.aborted) current.fallback = true;
      if (view === current && !operation.signal.aborted) report(ERRORS[error.message] ?? "Could not learn from this tab.", "error");
    } finally {
      if (view === current) {
        current.learning = undefined;
        instructions.hidden = true;
        current.busy = false;
        paint();
      }
    }
  }

  manual.addEventListener("click", () => void startDetection(false), options);
  learn.addEventListener("click", () => void startDetection(), options);

  for (const field of fields) {
    field.input.addEventListener("input", () => {
      field.proof = undefined;
      field.status.textContent = "";
      paint();
    }, options);
    field.button.addEventListener("click", async () => {
      if (field.button.disabled) return;
      const current = view;
      current.busy = true;
      field.proof = undefined;
      field.status.textContent = "Checking…";
      paint();
      try {
        const result = await request("site-action-check", current.url, {
          kind: field.kind, selector: field.input.value.trim(),
        });
        if (view !== current) return;
        field.proof = result.proof;
        field.status.textContent = "Passed";
      } catch (error) {
        if (view === current) field.status.textContent = error.rule ? ruleMessage(error.rule) : ERRORS[error.message] ?? "Browser check failed.";
      } finally {
        if (view === current) {
          current.busy = false;
          paint();
        }
      }
    }, options);
  }

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (final.disabled) return;
    const current = view;
    const selectors = Object.fromEntries(fields.map(field => [field.kind, field.input.value.trim()]));
    const proofs = Object.fromEntries(fields.map(field => [field.kind, field.proof]));
    current.busy = current.runningFinal = true;
    current.verified = false;
    paint();
    report("Sending the test message and waiting for its answer…", "info", 0);
    try {
      const result = await request("site-flow-verify", current.url, {selectors, proofs}, 55000);
      if (view !== current) return;
      current.verified = result.verified;
      for (const field of fields) field.saved = selectors[field.kind];
      report("Final test passed. Chat action verified and saved.", "success");
    } catch (error) {
      if (view !== current) return;
      if (error.message === "checks_required") clearProofs();
      report(error.rule ? ruleMessage(error.rule) : ERRORS[error.message] ?? "Final test failed.", "error");
    } finally {
      if (view === current) {
        current.busy = current.runningFinal = false;
        paint();
      }
    }
  }, options);

  return {
    show(url) {
      if (url === (view?.url ?? "")) return;
      view?.learning?.abort();
      if (dialog.open) dialog.close();
      form.reset();
      instructions.hidden = true;
      clearProofs();
      view = url ? {url} : undefined;
      paint();
      if (view) void load(view);
    },
  };
}
