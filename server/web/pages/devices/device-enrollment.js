import { manageDevice } from "./device-api.js";

export function mountEnrollment(root, lifetime, getSession, refresh) {
  const add = root.querySelector("#add-device");
  const dialog = root.querySelector("#device-dialog");
  const form = dialog.querySelector("form");
  const output = dialog.querySelector("dl");
  const status = dialog.querySelector("[role=status]");
  const listeners = { signal: lifetime };
  let pending;

  function clear() {
    pending?.abort();
    pending = undefined;
    form.reset();
    output.querySelectorAll("dd").forEach(value => { value.textContent = ""; });
    status.textContent = "";
  }

  function show(adding) {
    clear();
    form.hidden = !adding;
    output.hidden = true;
    if (!dialog.open) dialog.showModal();
  }

  async function send(fields) {
    const session = getSession();
    if (!session?.canManage || pending) return;
    const controller = new AbortController();
    pending = controller;
    status.textContent = "Working…";
    try {
      const result = await manageDevice(session.key, fields,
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
      form.hidden = true;
      status.textContent = "";
      output.hidden = false;
      output.querySelector("[data-device-id]").textContent = result.id;
      output.querySelector("[data-device-secret]").textContent = result.secret;
      if (fields.action === "add") refresh(session);
    } catch {
      if (!controller.signal.aborted && getSession() === session) status.textContent = "Device management unavailable.";
    } finally {
      if (pending === controller) pending = undefined;
    }
  }

  add.addEventListener("click", () => show(true), listeners);
  root.querySelector("#devices").addEventListener("click", event => {
    const button = event.target.closest("[data-reveal]");
    if (!button || !getSession()?.canManage) return;
    show(false);
    void send({ action: "reveal", id: button.dataset.reveal });
  }, listeners);
  form.addEventListener("submit", event => {
    event.preventDefault();
    void send({ action: "add", name: form.elements.deviceName.value });
  }, { signal: lifetime });
  const close = () => { if (dialog.open) dialog.close(); clear(); };
  dialog.querySelector("[data-close]").addEventListener("click", close, listeners);
  dialog.addEventListener("close", () => { if (!dialog.open) clear(); }, { signal: lifetime });
  lifetime.addEventListener("abort", close, { once: true });
  return { close, setAllowed: value => { add.hidden = !value; } };
}
