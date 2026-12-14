import { mountDevices } from "../../pages/devices/devices.js";

const root = document.querySelector("#app-view");
try {
  const response = await fetch(new URL("../../pages/devices/view.html", import.meta.url));
  if (!response.ok) throw new Error("Devices view unavailable");
  const template = document.createElement("template");
  template.innerHTML = await response.text();
  root.replaceChildren(template.content);
  mountDevices(root);
} catch {
  root.textContent = "The Devices panel could not load. Reload the page to try again.";
}
