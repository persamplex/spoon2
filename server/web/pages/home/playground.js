import { manageDevice } from "../devices/device-api.js";

export function mountPlayground(root) {
  const form = root.querySelector("#playground");
  const {device, site, kind, message} = form.elements;
  const output = form.querySelector("pre");
  const copy = form.querySelector("button");
  let pending;

  function preview() {
    const input = kind.value === "input-box";
    message.closest("label").hidden = !input;
    const body = {type:"site.action", id:device.value, url:site.value, kind:kind.value};
    if (input) body.message = message.value;
    output.textContent = site.value ? JSON.stringify(body, null, 2) : "";
    copy.disabled = !site.value || (input && !message.value);
    copy.textContent = "Copy JSON";
  }

  async function loadSites() {
    pending?.abort();
    const task = pending = new AbortController();
    site.replaceChildren(new Option(device.value ? "Loading…" : "Add a device first", ""));
    preview();
    if (!device.value) return;
    try {
      const result = await manageDevice({action:"site-list", id:device.value}, task.signal);
      if (task.signal.aborted) return;
      site.replaceChildren(...result.sites.map(url => new Option(url, url)));
      if (!site.length) site.add(new Option("Add a site in Devices", ""));
    } catch {
      if (task.signal.aborted) return;
      site.replaceChildren(new Option("Could not load sites", ""));
    }
    preview();
  }

  form.onsubmit = event => event.preventDefault();
  device.onchange = loadSites;
  site.onchange = kind.onchange = message.oninput = preview;
  copy.onclick = async () => {
    try {
      await navigator.clipboard.writeText(output.textContent);
      copy.textContent = "Copied";
    } catch { copy.textContent = "Select the JSON to copy"; }
  };

  return {
    show(devices) {
      pending?.abort();
      form.reset();
      site.replaceChildren();
      device.replaceChildren();
      output.textContent = "";
      if (!devices) return;
      for (const item of devices.filter(d => d.registered)) device.add(new Option(item.name, item.id));
      if (!device.length) device.add(new Option("No registered devices", ""));
      void loadSites();
    },
  };
}
