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
    anchor.title = name;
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
  const ids = Object.keys(sections);
  const direction = (from, to) => Math.sign(ids.indexOf(to) - ids.indexOf(from));
  const go = () => navigate(route());
  dock.addEventListener("keydown", event => {
    const index = [...dock.children].indexOf(event.target);
    if (index < 0 || event.altKey || event.metaKey || event.ctrlKey) return;
    const next = { ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: ids.length - 1 }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    dock.children[(next + ids.length) % ids.length].focus();
  }, {signal:lifetime});
  window.addEventListener("hashchange", go, {signal:lifetime});
  dock.addEventListener("click", event => {
    const current = event.target.closest("a[aria-current]");
    if (current && current.hash === "#devices") go();
  }, {signal:lifetime});
  const showApi = mountApi(root.querySelector("#api"));

  function show(id, devices) {
    dock.hidden = !id;
    dock.dataset.active = id || "";
    root.dataset.sectionName = id || "";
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
  return {route, show, direction};
}
