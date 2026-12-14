import { devicesPage } from "../../pages/devices/devices.js";

const pages = new Map([["devices", devicesPage]]);
const root = document.querySelector("#app-view");
let route;

async function showPage() {
  const name = location.hash.slice(1);
  route?.abort();
  const controller = new AbortController();
  route = controller;
  try {
    await (pages.get(name) ?? devicesPage)(root, controller.signal);
  } catch {
    if (!controller.signal.aborted) {
      controller.abort();
      root.textContent = "The panel could not load. Reload the page to try again.";
    }
  }
}

window.addEventListener("hashchange", showPage);
void showPage();
