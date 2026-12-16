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
