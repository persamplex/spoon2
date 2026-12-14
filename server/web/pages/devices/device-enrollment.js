import { manageDevice } from "./device-api.js";

export function mountEnrollment(root, lifetime, getSession, refresh) {
  const add = root.querySelector("#add-device");
  const dialog = root.querySelector("#device-dialog");
  const form = dialog.querySelector("form");
  const output = dialog.querySelector("dl");
  const key = output.querySelector("[data-connection-key]");
  const heading = dialog.querySelector("h2");
  const cancel = dialog.querySelector("[data-close]");
  const confirmation = dialog.querySelector("[data-delete-confirmation]");
  const confirm = confirmation.querySelector("[data-confirm-delete]");
  const deviceName = confirmation.querySelector("[data-delete-name]");
  const status = dialog.querySelector("[role=status]");
  const listeners = { signal: lifetime };
  let pending;
  let deletion;

  function clear() {
    pending?.abort();
    pending = undefined;
    form.reset();
    deletion = undefined;
    confirm.disabled = false;
    cancel.disabled = false;
    key.textContent = "";
    status.textContent = "";
  }

  function show(action) {
    clear();
    form.hidden = action !== "add";
    confirmation.hidden = action !== "delete";
    output.hidden = true;
    heading.textContent = action === "delete" ? "Delete device" : "Device setup";
    cancel.textContent = action === "delete" ? "Cancel" : "Close";
    if (!dialog.open) dialog.showModal();
    if (action === "delete") cancel.focus();
  }

  async function send(fields) {
    const session = getSession();
    if (!session || pending) return;
    const controller = new AbortController();
    pending = controller;
    status.textContent = "Working…";
    if (fields.action === "delete") confirm.disabled = cancel.disabled = true;
    try {
      const result = await manageDevice(fields,
        AbortSignal.any([lifetime, controller.signal, session.controller.signal]));
      if (controller.signal.aborted || getSession() !== session) return;
      if (result.error) {
        status.textContent = {
          invalid_name: "Enter a device name of up to 64 characters.",
          device_limit: "The device limit has been reached.",
          unknown_device: "This device could not be found.",
        }[result.error] ?? "Device management was rejected.";
        return;
      }
      if (fields.action === "delete") {
        close();
        refresh();
        return;
      }
      form.hidden = true;
      status.textContent = "";
      output.hidden = false;
      key.textContent = `SP2:${location.host}:${result.id}:${result.secret}`;
      if (fields.action === "add") refresh();
    } catch {
      if (!controller.signal.aborted && getSession() === session) status.textContent = "Device management unavailable.";
    } finally {
      if (pending === controller) {
        pending = undefined;
        confirm.disabled = cancel.disabled = false;
      }
    }
  }

  add.addEventListener("click", () => show("add"), listeners);
  root.querySelector("#devices").addEventListener("click", event => {
    const button = event.target.closest("[data-device-action]");
    if (!button || !getSession()) return;
    const action = button.dataset.deviceAction;
    const id = button.closest("[data-device-id]").dataset.deviceId;
    show(action);
    if (action === "delete") {
      deletion = id;
      deviceName.textContent = button.closest(".device").querySelector("strong").textContent;
    } else {
      void send({ action, id });
    }
  }, listeners);
  confirm.addEventListener("click", () => {
    if (deletion) void send({ action: "delete", id: deletion });
  }, listeners);
  dialog.addEventListener("cancel", event => {
    if (pending && deletion) event.preventDefault();
  }, listeners);
  output.querySelector("[data-copy-key]").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(key.textContent);
      if (dialog.open) status.textContent = "Connection key copied.";
    } catch {
      if (dialog.open) status.textContent = "Select the connection key and copy it manually.";
    }
  }, listeners);
  form.addEventListener("submit", event => {
    event.preventDefault();
    void send({ action: "add", name: form.elements.deviceName.value });
  }, { signal: lifetime });
  const close = () => { if (dialog.open) dialog.close(); clear(); };
  cancel.addEventListener("click", close, listeners);
  dialog.addEventListener("close", () => { if (!dialog.open) clear(); }, { signal: lifetime });
  lifetime.addEventListener("abort", close, { once: true });
  return { close, setAllowed: value => { add.hidden = !value; } };
}
