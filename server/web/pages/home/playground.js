import { decorateButtons } from "../../shared/components/icons.js";
import { manageDevice } from "../devices/device-api.js";

export function mountPlayground(root) {
  const form = root.querySelector("#playground");
  const {model,message,effort} = form.elements;
  message.dir = "auto";
  const log = form.querySelector("[data-chat]");
  const status = form.querySelector("[role=status]");
  const reset = form.querySelector("[data-reset]");
  const send = form.querySelector("[type=submit]");
  const jump = form.querySelector("[data-jump]");
  const prompts = form.querySelectorAll("[data-prompt]");
  const clock = new Intl.DateTimeFormat(undefined,{hour:"2-digit",minute:"2-digit"});
  let task, messages, user, latest;
  const nearEnd = () => log.scrollHeight - log.clientHeight - log.scrollTop < 48;
  const scroll = () => { log.scrollTop = log.scrollHeight; jump.hidden = true; };
  jump.onclick = scroll;
  log.onscroll = () => { jump.hidden = nearEnd(); };
  const observer = new ResizeObserver(() => {
    if (jump.hidden) scroll();
  });
  const pending = new Set();

  function update() {
    const count = pending.size;
    status.textContent = count > 1 ? count + " replies in progress" : "";
    reset.disabled = effort.disabled = model.disabled = count > 0;
  }

  function clear() {
    for (const request of pending) request.abort();
    pending.clear();
    messages = [];
    user = crypto.randomUUID();
    log.replaceChildren();
    message.value = status.textContent = "";
    jump.hidden = true;
    resize();
  }

  function resize() {
    message.style.height = "auto";
    message.style.height = message.scrollHeight + "px";
    send.disabled = message.disabled || !message.value.trim();
  }

  function copyButton(body) {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.icon = "copy";
    button.setAttribute("aria-label","Copy reply");
    button.onclick = async () => {
      button.disabled = true;
      try {
        await navigator.clipboard.writeText(body.textContent);
        button.textContent = "Copied";
      } catch {
        button.textContent = "Select text to copy";
      }
      setTimeout(() => {
        button.disabled = false;
        button.replaceChildren();
        decorateButtons(button.parentElement);
      },1600);
    };
    return button;
  }

  function bubble(role,text) {
    const row = document.createElement("article");
    row.className = "chat-turn " + role + "-turn";
    const meta = document.createElement("header");
    const time = document.createElement("time");
    time.textContent = clock.format(new Date());
    meta.append(role === "user" ? "You" : model.selectedOptions[0].dataset.name, time);
    const body = document.createElement("div");
    body.dir = "auto";
    body.className = role;
    body.textContent = text;
    row.append(meta,body);
    if (role === "assistant") {
      row.classList.add("typing");
      meta.append(copyButton(body));
      decorateButtons(meta);
    }
    log.append(row);
    scroll();
    return (value, state = "streaming", details) => {
      if (details) {
        const selected = Array.from(model.options).find(option => option.value === details.selected);
        if (selected && model.value === "auto") meta.firstChild.textContent = "Auto · " + selected.dataset.name;
        if (Number.isFinite(details.first_ms)) {
          const timing = document.createElement("span");
          timing.className = "chat-latency";
          timing.textContent = (details.first_ms / 1000).toFixed(1) + "s to first text";
          meta.insertBefore(timing, time);
        }
      }
      const follow = nearEnd();
      row.classList.remove("typing","streaming");
      row.classList.add(state);
      if (state === "streaming" && body.firstChild && value.startsWith(body.textContent)) {
        body.firstChild.appendData(value.slice(body.firstChild.length));
      } else if (body.textContent !== value) body.textContent = value;
      if (follow) scroll();
      else jump.hidden = false;
    };
  }

  function busy(value) {
    message.disabled = effort.disabled = model.disabled = reset.disabled = value;
    for (const prompt of prompts) prompt.disabled = value;
    resize();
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
          const host = new URL(site.url).host;
          const option = new Option([label,host,site.name].join(" · "),id);
          option.dataset.name = label === "Default" ? host : label;
          option.dataset.levels = JSON.stringify(site.levels);
          model.add(option);
        }
      }
      if (model.length) {
        const auto = new Option("Auto · Fastest available", "auto");
        auto.dataset.name = "Auto";
        auto.dataset.levels = JSON.stringify([...new Set(sites.flatMap(site => site.levels))]);
        model.add(auto, 0);
      }
      status.textContent = model.length ? "" : "Verify a site in Devices first.";
      loadLevels();
      busy(!model.length);
    } catch {
      if (!signal.aborted) status.textContent = "Could not load models.";
    }
  }

  function loadLevels() {
    const levels = JSON.parse(model.selectedOptions[0]?.dataset.levels || "[]");
    effort.replaceChildren(new Option("Default",""));
    for (const level of levels) effort.add(new Option(level[0].toUpperCase()+level.slice(1),level));
    effort.closest("label").hidden = !levels.length;
  }

  reset.onclick = effort.onchange = () => { clear(); message.focus(); };
  model.onchange = () => { loadLevels(); clear(); message.focus(); };
  message.oninput = resize;
  message.onkeydown = event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
      event.preventDefault();
      if (!send.disabled) form.requestSubmit();
    }
  };
  for (const prompt of prompts) prompt.onclick = () => {
    message.value = prompt.dataset.prompt;
    resize();
    message.focus();
  };
  form.onsubmit = async event => {
    event.preventDefault();
    if (send.disabled || !message.value.trim()) return;
    const requestTask = latest = new AbortController();
    const {signal} = requestTask;
    pending.add(requestTask);
    const turns = [...messages,{role:"user",content:message.value}];
    bubble("user",message.value);
    const reply = bubble("assistant","");
    message.value = "";
    resize();
    message.focus();
    update();
    let received = "", frame;
    try {
      const request = {action:"api-playground",replace_preview:true,model:model.value,effort:effort.value || undefined,user,messages:turns};
      const result = await manageDevice(request,signal,95000,delta => {
        received = typeof delta === "string" ? received + delta : delta.replace;
        frame ??= requestAnimationFrame(() => {
          frame = undefined;
          if (!signal.aborted) reply(received);
        });
      });
      if (signal.aborted) return;
      if (result.error || !result.answer) throw Error(result.error || "Missing answer");
      reply(result.answer,"done",result);
      if (requestTask === latest) messages = [...turns,{role:"assistant",content:result.answer}];
    } catch (error) {
      if (signal.aborted) return;

      const hints = {
        no_reply: "No reply appeared after the send attempt. Check the conversation before sending again.",
        answer_incomplete: "The response did not finish in time. Check the conversation for a late reply.",
        element_missing: "A saved chat control did not appear. Check that the project loaded and you are signed in.",
        input_not_empty: "The site restored its draft. Sending was stopped to avoid mixing messages.",
        input_failed: "The website editor did not accept the full message. Sending was stopped.",
        wrong_tab: "The browser did not reach the verified site. Check its address and sign-in state.",
      };
      reply(hints[error.message] || error.message.replaceAll("_"," ") + ". Check the site before retrying.","failed");
    } finally {
      cancelAnimationFrame(frame);
      if (pending.delete(requestTask)) update();
    }
  };

  return {show(visible) {
    task?.abort();
    clear();
    busy(true);
    model.replaceChildren();
    loadLevels();
    observer.disconnect();
    if (visible) { observer.observe(log); load(); }
  }};
}
