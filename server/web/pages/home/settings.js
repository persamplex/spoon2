import { manageDevice } from "../devices/device-api.js";

const options = {
  global_keys: ["Global API keys", "Allow keys for all verified sites. Turning this off pauses global keys."],
  playground: ["Playground", "Allow test conversations from this panel."],
  memory: ["Conversation memory", "Resume matching conversations for up to 15 minutes."],
  structured: ["JSON replies", "Ask for structured replies and extract the content field."],
  live: ["Live streaming", "Send text as it appears. Disable to wait for the full answer."],
  repair: ["Automatic correction", "Request one correction for invalid JSON. This uses one extra turn."],
};

export function mountSettings(panel) {
  const list = panel.querySelector("[data-options]");
  const status = panel.querySelector("[role=status]");
  let task;
  const switches = {};
  for (const [name,[title,hint]] of Object.entries(options)) {
    const row = document.createElement("label");
    row.className = "card";
    row.innerHTML = '<strong></strong><span></span><input type="checkbox" role="switch">';
    row.querySelector("strong").textContent = title;
    row.querySelector("span").textContent = hint;
    const input = switches[name] = row.querySelector("input");
    input.setAttribute("aria-label", title);
    input.onchange = () => update({action:"api-settings",name,enabled:input.checked});
    list.append(row);
  }

  async function update(fields) {
    const {signal} = task = new AbortController();
    list.inert = true;
    status.textContent = fields.name ? "Saving…" : "Loading…";
    try {
      const {settings} = await manageDevice(fields,signal);
      if (signal.aborted) return;
      for (const [name,input] of Object.entries(switches)) input.checked = settings[name];
      switches.repair.disabled = !settings.structured;
      status.textContent = fields.name ? "Saved" : "";
      list.inert = false;
    } catch {
      if (!signal.aborted) status.textContent = "Could not confirm settings. Reopen this page.";
    }
  }
  return visible => {
    task?.abort();
    if (visible) update({action:"api-list"});
  };
}
