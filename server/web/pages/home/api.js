import { manageDevice } from "../devices/device-api.js";

export function mountApi(panel) {
  const get = selector => panel.querySelector(selector);
  const select = get("[data-site]"), create = get("[data-create]");
  const keyName = get("[data-key-name]");
  const secret = get("[data-secret]"), status = get("[role=status]");
  const base = location.origin + "/v1";
  get("#api-endpoint").textContent = base;
  get("[data-legacy]").textContent = "wss://" + location.host + "/spoon2/manage";
  let state, task;

  function clearKey() {
    secret.hidden = true;
    secret.querySelector("pre").textContent = "";
    get("[data-copy]").textContent = "Copy key";
  }

  function row(name, value) {
    const line = document.createElement("div");
    line.className = "api-row";
    const title = document.createElement("strong"), code = document.createElement("code");
    title.textContent = name;
    code.textContent = value;
    line.append(title, code);
    return line;
  }

  function render() {
    const global = state.settings.global_keys;
    select.closest("label").hidden = global;
    get("[data-scope]").textContent = global ? "New keys cover all verified sites and devices." : "New keys are site-specific.";
    const sites = global ? state.sites : state.sites.slice(select.selectedIndex,select.selectedIndex+1);
    const keys = get("[data-keys]");
    keys.replaceChildren();
    for (const key of state.keys) {
      const match = state.sites.find(s => s.id === key.device_id && s.url === key.url);
      const scope = !key.url ? (global ? "All verified sites" : "Global key · paused") : (match?.name || "Unverified") + " · " + new URL(key.url).host;
      const line = row(key.name || "Unnamed key", scope + " · " + key.id.slice(0,8) + " · " + new Date(key.created).toLocaleString());
      const revoke = document.createElement("button");
      revoke.type = "button";
      revoke.className = "button-danger";
      revoke.textContent = "Revoke";
      revoke.onclick = () => {
        if (revoke.textContent === "Revoke") revoke.textContent = "Confirm revoke";
        else load("api-revoke", {key_id:key.id});
      };
      line.append(revoke);
      keys.append(line);
    }
    const models = sites.flatMap(s => Object.entries(s.models).map(([id,label]) => [id, s.name + " · " + new URL(s.url).host + " · " + label]));
    get("[data-models]").replaceChildren(...models.map(([id,label]) => row(label,id)));
    get("[data-levels]").textContent = sites.filter(s => s.levels.length).map(s => s.name + " · " + new URL(s.url).host + " · " + s.levels.join(", ")).join(" / ");
    get("[data-example]").textContent = [
      "from openai import OpenAI",
      'client = OpenAI(base_url="' + base + '", timeout=100, max_retries=0)',
      "# Set OPENAI_API_KEY to your Spoon2 key",
      "reply = client.chat.completions.create(",
      '    model="' + (models[0]?.[0] || "MODEL_ID") + '",',
      '    messages=[{"role":"user","content":"Hello"}],',
      ")",
      "print(reply.choices[0].message.content)"
    ].join("\n");
  }

  async function load(action, fields = {}) {
    if (task) return;
    const controller = task = new AbortController();
    const previous = state?.sites[select.selectedIndex];
    clearKey();
    panel.inert = true;
    status.textContent = "Loading…";
    try {
      const result = await manageDevice({action,...fields},controller.signal);
      if (controller.signal.aborted) return;
      if (result.error === "invalid_key_name") {
        status.textContent = "Enter a printable name up to 64 characters.";
        return;
      }
      if (!result.sites || !result.keys) throw Error();
      const {key, ...data} = result;
      state = data;
      select.replaceChildren(...state.sites.map(s => new Option(s.name + " · " + s.url)));
      const index = state.sites.findIndex(s => s.id === previous?.id && s.url === previous.url);
      if (index >= 0) select.selectedIndex = index;
      create.disabled = !state.sites.length;
      status.textContent = create.disabled ? "Verify a site in Devices to enable API access." :
        action === "api-revoke" ? "Key revoked." : "";
      if (key) {
        keyName.value = "";
        secret.querySelector("pre").textContent = key;
        secret.hidden = false;
      }
      render();
    } catch {
      if (!controller.signal.aborted) status.textContent = "Request failed. Refresh to check the current keys.";
    } finally {
      if (task === controller) { task = null; panel.inert = false; }
    }
  }

  select.onchange = () => { clearKey(); render(); };
  create.onclick = () => {
    const name = keyName.value.trim();
    if (state.settings.global_keys) return load("api-create",{name});
    const {id,url} = state.sites[select.selectedIndex];
    load("api-create",{id,url,name});
  };
  get("[data-refresh]").onclick = () => load("api-list");
  get("[data-hide]").onclick = clearKey;
  get("[data-copy]").onclick = async event => {
    try {
      await navigator.clipboard.writeText(secret.querySelector("pre").textContent);
      event.target.textContent = "Copied";
    } catch { status.textContent = "Select the key to copy it."; }
  };
  return visible => {
    task?.abort();
    task = state = null;
    keyName.value = "";
    panel.inert = create.disabled = true;
    clearKey();
    select.replaceChildren();
    get("[data-keys]").replaceChildren();
    get("[data-models]").replaceChildren();
    get("[data-levels]").textContent = get("[data-example]").textContent = "";
    if (visible) load("api-list");
  };
}
