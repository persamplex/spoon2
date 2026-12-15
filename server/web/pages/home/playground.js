import { manageDevice } from "../devices/device-api.js";

export function mountPlayground(root) {
  const form = root.querySelector("#playground");
  const {model,message} = form.elements;
  const log = form.querySelector("[data-chat]");
  const status = form.querySelector("[role=status]");
  const reset = form.querySelector("[data-reset]");
  const send = form.querySelector("[type=submit]");
  let task, messages, user, latest;
  const pending = new Set();

  function update() {
    const count = pending.size;
    status.textContent = count > 1 ? count + " requests in progress · Each replies independently" :
      count ? "Waiting for reply…" : "";
    reset.disabled = model.disabled = count > 0;
  }

  function clear() {
    for (const request of pending) request.abort();
    pending.clear();
    messages = [];
    user = crypto.randomUUID();
    log.replaceChildren();
    message.value = status.textContent = "";
  }

  function bubble(role,text) {
    const item = document.createElement("div");
    item.dir = "auto";
    item.className = role;
    item.textContent = text;
    log.append(item);
    log.scrollTop = log.scrollHeight;
    return item;
  }

  function busy(value) {
    message.disabled = model.disabled = send.disabled = reset.disabled = value;
  }

  async function load() {
    const {signal} = task = new AbortController();
    status.textContent = "Loading models…";
    try {
      const {settings,sites} = await manageDevice({action:"api-list"},signal);
      if (signal.aborted) return;
      if (!settings.playground) return void (status.textContent = "Enable Playground in Settings.");
      for (const site of sites) {
        for (const [id,label] of Object.entries(site.models)) {
          model.add(new Option([label,new URL(site.url).host,site.name].join(" · "),id));
        }
      }
      status.textContent = model.length ? "" : "Verify a site in Devices first.";
      busy(!model.length);
    } catch {
      if (!signal.aborted) status.textContent = "Could not load models.";
    }
  }

  reset.onclick = model.onchange = clear;
  form.onsubmit = async event => {
    event.preventDefault();
    if (send.disabled || !message.value.trim()) return;
    const requestTask = latest = new AbortController();
    const {signal} = requestTask;
    pending.add(requestTask);
    const turns = [...messages,{role:"user",content:message.value}];
    bubble("user",message.value);
    const reply = bubble("assistant","…");
    message.value = "";
    message.focus();
    update();
    let received = "";
    try {
      const request = {action:"api-playground",model:model.value,user,messages:turns};
      const result = await manageDevice(request,signal,95000,delta => {
        received += delta;
        reply.textContent = received;
        log.scrollTop = log.scrollHeight;
      });
      if (signal.aborted) return;
      if (result.error || !result.answer) throw Error(result.error || "Missing answer");
      reply.textContent = result.answer;
      if (requestTask === latest) messages = [...turns,{role:"assistant",content:result.answer}];
      log.scrollTop = log.scrollHeight;
    } catch (error) {
      if (signal.aborted) return;

      const hints = {
        input_not_empty: "The site restored its draft. Sending was stopped to avoid mixing messages.",
        input_failed: "The website editor did not accept the full message. Sending was stopped.",
        wrong_tab: "The browser did not reach the verified site. Check its address and sign-in state.",
      };
      reply.textContent = hints[error.message] || error.message.replaceAll("_"," ") + ". Check the site before retrying.";
    } finally {
      if (pending.delete(requestTask)) update();
    }
  };

  return {show(visible) {
    task?.abort();
    clear();
    busy(true);
    model.replaceChildren();
    if (visible) load();
  }};
}
