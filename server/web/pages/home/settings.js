import { manageDevice } from "../devices/device-api.js";

const options = {
  global_keys: ["Global API keys", "Allow keys for all verified sites. Turning this off pauses global keys."],
  playground: ["Playground", "Allow test conversations from this panel."],
  memory: ["Conversation memory", "Reuse the same tab for matching conversations and send only new turns."],
  idle_page: ["Idle Page", "Keep blank tabs ready for each verified site on its connected device."],
  keep_alive: ["Keep Alive Page", "Close inactive background chats after the last reply. Turn off to keep them open."],
  structured: ["API JSON replies", "Extract content from structured API replies. Playground displays the website’s text directly."],
  live: ["Live streaming", "Send text as it appears. Disable to wait for the full answer."],
  repair: ["API automatic correction", "Request one correction for invalid JSON. This uses one extra API turn."],
};

const numbers = {
  idle_page: ["idle_count","Pages per site",10],
  keep_alive: ["keep_seconds","Seconds after reply",86400],
};

export function mountSettings(panel) {
  const list = panel.querySelector("[data-options]");
  const status = panel.querySelector("[role=status]");
  let task;
  const switches = {}, values = {};
  for (const [name,[title,hint]] of Object.entries(options)) {
    const row = document.createElement("label");
    row.className = "card";
    row.innerHTML = '<strong></strong><span></span><input type="checkbox" role="switch">';
    row.querySelector("strong").textContent = title;
    row.querySelector("span").textContent = hint;
    const input = switches[name] = row.querySelector("input");
    input.setAttribute("aria-label", title);
    input.onchange = () => update({action:"api-settings",name,enabled:input.checked});
    if (!numbers[name]) {
      list.append(row);
      continue;
    }
    const [key,label,max] = numbers[name];
    const group = document.createElement("div");
    group.className = "card page-option";
    row.className = "";
    const control = document.createElement("label");
    control.className = "page-value";
    control.textContent = label;
    const value = values[name] = document.createElement("input");
    Object.assign(value,{type:"number",min:"1",max:String(max),step:"1",required:true,name:key});
    value.onchange = () => {
      if (!value.reportValidity()) {
        status.textContent = "Enter a whole number from 1 to " + max + ".";
        return;
      }
      update({action:"api-settings",name:key,value:value.valueAsNumber});
    };
    value.onkeydown = event => { if (event.key === "Enter") value.blur(); };
    control.append(value);
    group.append(row,control);
    list.append(group);
  }

  async function update(fields) {
    const {signal} = task = new AbortController();
    list.inert = true;
    status.textContent = fields.name ? "Saving…" : "Loading…";
    try {
      const {settings} = await manageDevice(fields,signal);
      if (signal.aborted) return;
      for (const [name,input] of Object.entries(switches)) input.checked = settings[name];
      for (const [name,value] of Object.entries(values)) {
        value.value = settings[value.name];
        value.disabled = !settings[name];
      }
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
