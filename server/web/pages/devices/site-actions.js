import { parse } from "../../shared/vendor/acorn.js";

export function mountSiteActions(root, lifetime, request, getSite) {
  const dialog = root.querySelector("#site-action-editor");
  const title = dialog.querySelector("h2");
  const form = dialog.querySelector("form");
  const source = form.elements.source;
  const status = form.querySelector("[role=status]");
  const check = form.querySelector("[data-action-check]");
  const save = form.querySelector("[type=submit]");
  const options = { signal: lifetime };
  let edit;

  function setReady(ready) {
    source.disabled = check.disabled = save.disabled = !ready;
  }

  function valid() {
    try {
      // Parse a function body so snippets can use return and await.
      parse(source.value, { ecmaVersion: "latest", allowReturnOutsideFunction: true,
        allowAwaitOutsideFunction: true });
      return true;
    } catch (error) {
      status.textContent = "Syntax error near line " + Math.max(1, (error.loc?.line ?? 1)) + ".";
      return false;
    }
  }

  async function open(button) {
    const current = { url: getSite(), kind: button.dataset.siteAction };
    if (!current.url || dialog.open) return;
    edit = current;
    title.textContent = button.textContent;
    source.value = "";
    status.textContent = "Loading…";
    setReady(false);
    dialog.showModal();
    try {
      const result = await request("site-action-get", current.url, {kind: current.kind});
      if (edit !== current || !dialog.open) return;
      source.value = result.source;
      status.textContent = "";
      setReady(true);
      source.focus();
    } catch {
      if (edit === current) status.textContent = "Could not load this action. Close and reopen it to retry.";
    }
  }

  for (const button of root.querySelectorAll("[data-site-action]")) {
    button.addEventListener("click", () => void open(button), options);
  }
  dialog.querySelector("[data-action-close]").addEventListener("click", () => dialog.close(), options);
  dialog.addEventListener("close", () => { if (!dialog.open) edit = undefined; }, options);
  source.addEventListener("input", () => { status.textContent = ""; }, options);
  check.addEventListener("click", () => {
    if (valid()) status.textContent = "Syntax is valid.";
  }, options);

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (!edit || save.disabled || !valid()) return;
    const current = edit;
    setReady(false);
    status.textContent = "Saving…";
    try {
      await request("site-action-save", current.url, {kind: current.kind, source: source.value});
      if (edit === current) status.textContent = "Saved.";
    } catch {
      if (edit === current) status.textContent = "Could not save this action. Try again.";
    } finally {
      if (edit === current) setReady(true);
    }
  }, options);

  return () => {
    edit = undefined;
    if (dialog.open) dialog.close();
  };
}
