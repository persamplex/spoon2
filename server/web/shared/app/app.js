import { panelPage } from "../../pages/devices/devices.js";

const root = document.querySelector("#app-view");
const controller = new AbortController();
panelPage(root, controller.signal).catch(() => {
  controller.abort();
  root.textContent = "The panel could not load. Reload the page to try again.";
});
