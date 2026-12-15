import { mountSettings } from "./settings.js";
import { mountApi } from "./api.js";
import { decorateButtons } from "../../shared/components/icons.js";
import { mountPlayground } from "./playground.js";

const sections = {
  home: ["Home"],
  devices: ["Devices", "Manage connected browsers and sites"],
  playground: ["Playground", "Choose a model and chat"],
  settings: ["Settings", "Control access and replies"],
  api: ["API", "Manage keys and explore models"],
};

function link(id, card = false) {
  const [name, hint] = sections[id];
  const anchor = document.createElement("a");
  anchor.href = "#" + id;
  anchor.dataset.icon = id;
  anchor.setAttribute("aria-label", name);
  if (card) {
    anchor.className = "card";
    anchor.innerHTML = "<strong></strong><span></span>";
    anchor.querySelector("strong").textContent = name;
    anchor.querySelector("span").textContent = hint;
  } else {
    anchor.dataset.hint = name;
    anchor.textContent = name;
  }
  return anchor;
}

export function mountHome(root, lifetime, trail, navigate) {
  const dock = document.querySelector("#dock");
  const home = root.querySelector("#home");
  const pages = root.querySelectorAll("[data-section]");
  const settings = mountSettings(root.querySelector("#settings"));
  const playground = mountPlayground(root);
  for (const id of Object.keys(sections)) {
    dock.append(link(id));
    if (id !== "home") home.append(link(id, true));
  }
  decorateButtons(home);
  decorateButtons(dock);
  const route = () => Object.hasOwn(sections, location.hash.slice(1)) ? location.hash.slice(1) : "home";
  const go = () => navigate(route());
  window.addEventListener("hashchange", go, {signal:lifetime});
  dock.addEventListener("click", event => {
    const current = event.target.closest("a[aria-current]");
    if (current && current.hash === "#devices") go();
  }, {signal:lifetime});
  const showApi = mountApi(root.querySelector("#api"));

  function show(id, devices) {
    dock.hidden = !id;
    for (const anchor of dock.children) {
      if (anchor.hash === "#" + id) anchor.setAttribute("aria-current", "page");
      else anchor.removeAttribute("aria-current");
    }
    for (const page of pages) page.hidden = page.id !== id;
    settings(id === "settings");
    showApi(id === "api");
    playground.show(id === "playground" ? devices : null);
    if (!id || id === "devices") return;
    const [title] = sections[id];
    root.querySelector("#page-title").textContent = title;
    document.title = title + " · Spoon2";
    trail(id === "home" ? [[title]] : [["Home", () => location.hash = "home"], [title]]);
  }
  return {route, show};
}
