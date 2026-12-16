const customDefaults = {background:"#0b1924", surface:"#142b38", accent:"#87e6d5"};
const validHex = value => typeof value === "string" && /^#[0-9a-f]{6}$/i.test(value);
const luminance = hex => [1,3,5].map(i => parseInt(hex.slice(i,i+2),16) / 255)
  .map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4)
  .reduce((sum,v,i) => sum + v * [.2126,.7152,.0722][i], 0);
const foreground = hex => luminance(hex) > .179 ? "#000000" : "#ffffff";

function mountHomeTheme() {
  const masthead = document.querySelector(".masthead");
  if (!masthead || masthead.querySelector(".theme-picker")) return;
  const key = "spoon2-home-theme", colorKey = key + "-colors";
  const modes = new Map([["dark","Dark"],["light","Light"],["system","System"],["custom","Custom"]]);
  const system = matchMedia("(prefers-color-scheme: light)");
  let saved, colors = {...customDefaults};
  try {
    saved = localStorage.getItem(key);
    const stored = JSON.parse(localStorage.getItem(colorKey));
    for (const name in colors) if (validHex(stored?.[name])) colors[name] = stored[name];
  } catch { /* Storage is optional. */ }
  const root = document.documentElement;
  const make = (tag, text) => {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    return node;
  };
  const button = (text, cls) => {
    const node = make("button", text);
    node.type = "button";
    node.className = cls;
    return node;
  };
  const label = make("label", "Theme ");
  label.className = "theme-picker";
  const select = make("select");
  for (const [value,name] of modes) {
    const option = make("option",name);
    option.value = value;
    select.append(option);
  }
  select.value = modes.has(saved) ? saved : "dark";
  label.append(select);
  const edit = button("Colors","theme-colors-button");
  edit.setAttribute("aria-haspopup","dialog");
  const dialog = make("dialog");
  dialog.className = "theme-colors-dialog";
  dialog.setAttribute("aria-labelledby","theme-colors-title");
  const title = make("h2","Custom theme");
  title.id = "theme-colors-title";
  dialog.append(title);
  const fields = [];
  for (const [name,text] of [["background","Background"],["surface","Panels"],["accent","Accent"]]) {
    const row = make("div");
    row.className = "theme-color-row";
    const caption = make("label",text);
    const color = make("input"), hex = make("input");
    color.type = "color";
    color.id = "spoon-color-" + name;
    caption.htmlFor = color.id;
    hex.type = "text";
    hex.maxLength = 7;
    hex.spellcheck = false;
    hex.setAttribute("aria-label",text + " hex color");
    hex.pattern = "#[0-9a-fA-F]{6}";
    color.value = hex.value = colors[name];
    const change = value => {
      if (!validHex(value)) return;
      colors[name] = value.toLowerCase();
      color.value = hex.value = colors[name];
      saveColors();
    };
    color.addEventListener("input",() => change(color.value));
    hex.addEventListener("input",() => change(hex.value));
    hex.addEventListener("blur",() => { hex.value = colors[name]; });
    fields.push([name,color,hex]);
    row.append(caption,color,hex);
    dialog.append(row);
  }
  const actions = make("div");
  actions.className = "theme-color-actions";
  const reset = button("Reset colors","theme-color-reset");
  const close = button("Done","theme-color-close");
  actions.append(reset,close);
  dialog.append(actions);
  masthead.append(label,edit,dialog);

  function apply() {
    const mode = select.value;
    root.dataset.spoonTheme = mode === "system" ? (system.matches ? "light" : "dark") : mode;
    edit.hidden = mode !== "custom";
    for (const [name,value] of Object.entries(colors)) root.style.setProperty("--custom-" + name,value);
    root.style.setProperty("--custom-background-ink",foreground(colors.background));
    root.style.setProperty("--custom-surface-ink",foreground(colors.surface));
    root.style.setProperty("--custom-accent-ink",foreground(colors.accent));
    const a = luminance(colors.accent), s = luminance(colors.surface);
    root.style.setProperty("--custom-link", (Math.max(a,s)+.05)/(Math.min(a,s)+.05) >= 4.5 ? colors.accent : foreground(colors.surface));
    root.dataset.spoonCustomScheme = foreground(colors.surface) === "#000000" ? "light" : "dark";
  }
  function saveColors() {
    apply();
    try { localStorage.setItem(colorKey,JSON.stringify(colors)); } catch {}
  }
  select.addEventListener("change",() => {
    apply();
    try { localStorage.setItem(key,select.value); } catch {}
    if (select.value === "custom" && !dialog.open) dialog.showModal();
  });
  edit.addEventListener("click",() => { if (!dialog.open) dialog.showModal(); });
  close.addEventListener("click",() => dialog.close());
  reset.addEventListener("click",() => {
    colors = {...customDefaults};
    for (const [name,color,hex] of fields) color.value = hex.value = colors[name];
    saveColors();
  });
  system.addEventListener("change",apply);
  apply();
}
mountHomeTheme();

// CSS hot reload for the visible home panel. No API calls or document reload.
const base = new URL("shared/panel-ui/design.css", location.href);
const initial = document.querySelector("[data-panel-design]");
if (initial && "adoptedStyleSheets" in document && "replaceSync" in CSSStyleSheet.prototype) {
  let latest, sheet, pending = false;
  async function refresh() {
    const home = document.getElementById("home");
    if (pending || document.hidden || !home || home.closest("[hidden]")) return;
    if (location.hash && location.hash !== "#home") return;
    pending = true;
    try {
      const response = await fetch(base, {cache:"no-store"});
      if (!response.ok) return;
      const css = await response.text();
      if (latest === css) return;
      if (!sheet) {
        const first = new CSSStyleSheet();
        first.replaceSync(css);
        document.adoptedStyleSheets = [...document.adoptedStyleSheets, first];
        initial.disabled = true;
        sheet = first;
      } else {
        sheet.replaceSync(css);
      }
      latest = css;
    } catch { /* Keep the last working appearance. */ }
    finally { pending = false; }
  }
  refresh();
  setInterval(refresh, 2000);
  addEventListener("hashchange", refresh);
  document.addEventListener("visibilitychange", refresh);
}
