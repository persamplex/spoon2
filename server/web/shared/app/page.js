import { decorateButtons } from "../components/icons.js";

export function createPage({ title, description = "", view, mount }) {
  return async function renderPage(root, signal) {
    const response = await fetch(view, { signal });
    if (!response.ok) throw new Error("Page template unavailable");
    const content = document.createElement("template");
    content.innerHTML = await response.text();
    if (signal.aborted) return;

    const frame = document.createElement("template");
    frame.innerHTML = `
      <section class="panel page-panel" aria-labelledby="page-title">
        <header class="page-header">
          <div>
            <span class="card-symbol page-symbol" aria-hidden="true"></span>
            <h1 id="page-title" tabindex="-1"></h1>
            <p class="page-description"></p>
          </div>
          <div class="page-actions"></div>
        </header>
      </section>`;
    const panel = frame.content.firstElementChild;
    const heading = panel.querySelector("h1");
    heading.textContent = title;
    const intro = panel.querySelector(".page-description");
    intro.textContent = description;
    const actions = panel.querySelector(".page-actions");
    for (const action of content.content.querySelectorAll("[data-page-action]")) actions.append(action);
    for (const dialog of content.content.querySelectorAll(".panel-dialog")) dialog.classList.add("scroll-card");
    panel.append(content.content);
    decorateButtons(panel);
    root.replaceChildren(panel);
    document.title = title + " · Spoon2";
    mount?.(panel, signal);
  };
}
