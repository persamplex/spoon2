// Theme preferences are local to this browser, and affect the Home view only.
function mountHomeTheme() {
  const masthead = document.querySelector(".masthead");
  if (!masthead || masthead.querySelector(".theme-picker")) return;
  const key = "spoon2-home-theme";
  const modes = new Map([["dark", "Dark"], ["light", "Light"], ["system", "System"]]);
  const system = matchMedia("(prefers-color-scheme: light)");
  let saved;
  try { saved = localStorage.getItem(key); } catch { /* Storage is optional. */ }
  const label = document.createElement("label");
  label.className = "theme-picker";
  label.textContent = "Theme ";
  const select = document.createElement("select");
  for (const [value, name] of modes) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = name;
    select.append(option);
  }
  select.value = modes.has(saved) ? saved : "dark";
  const apply = () => {
    document.documentElement.dataset.spoonTheme =
      (select.value === "system" ? (system.matches ? "light" : "dark") : select.value);
  };
  select.addEventListener("change", () => {
    apply();
    try { localStorage.setItem(key, select.value); } catch { /* Keep current choice. */ }
  });
  system.addEventListener("change", apply);
  label.append(select);
  masthead.append(label);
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
