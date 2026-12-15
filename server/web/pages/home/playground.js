import { manageDevice } from "../devices/device-api.js";

export function mountPlayground(root) {
  const form = root.querySelector("#playground");
  const {model,message} = form.elements;
  const log = form.querySelector("[data-chat]");
  const status = form.querySelector("[role=status]");
  const reset = form.querySelector("[data-reset]");
  const send = form.querySelector("[type=submit]");
  let task, messages, user;

  function clear() {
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
    const {signal} = task = new AbortController();
    const turns = [...messages,{role:"user",content:message.value}];
    const question = bubble("user",message.value);
    const reply = bubble("assistant","");
    busy(true);
    status.textContent = "Waiting for reply…";
    try {
      const request = {action:"api-playground",model:model.value,user,messages:turns};
      const result = await manageDevice(request,signal,95000,delta => {
        reply.textContent += delta;
        log.scrollTop = log.scrollHeight;
      });
      if (signal.aborted) return;
      if (result.error || !result.answer) throw Error(result.error || "Missing answer");
      reply.textContent = result.answer;
      messages = [...turns,{role:"assistant",content:result.answer}];
      status.textContent = message.value = "";
      log.scrollTop = log.scrollHeight;
    } catch (error) {
      if (signal.aborted) return;
      question.remove();
      reply.remove();
      const hints = {
        input_not_empty: "An unsent draft is in the website editor. Save or clear it on the device, then try again.",
        input_failed: "The website editor did not accept the full message. Check the draft before retrying.",
        wrong_tab: "The browser did not reach the verified site. Check its address and sign-in state.",
      };
      status.textContent = hints[error.message] || error.message.replaceAll("_"," ") + ". Check the site before retrying.";
    } finally {
      if (!signal.aborted) { busy(false); message.focus(); }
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
