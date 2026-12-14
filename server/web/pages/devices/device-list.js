import { createCardList } from "../../shared/components/cards.js";

const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

export function deviceKind(device) {
  return device.kind === "windows_bridge" ? "Windows bridge" : "Chrome extension";
}

export function deviceName(device) {
  return device.name ?? deviceKind(device);
}

export function updatePresence(root, device) {
  const badge = root.querySelector("[data-presence]");
  badge.textContent = device.online ? "Online" : "Offline";
  badge.classList.toggle("online", device.online);
  const time = root.querySelector("time");
  time.dateTime = device.last_seen ?? "";
  time.textContent = device.last_seen
    ? "Last heartbeat · " + dateFormat.format(new Date(device.last_seen)) : "No heartbeat yet";
}

export function createDeviceList(list, template) {
  return createCardList(list, {
    key: device => device.id,
    create: () => template.content.firstElementChild.cloneNode(true),
    update(card, device) {
      card.dataset.deviceId = device.id;
      card.querySelector("strong").textContent = deviceName(device);
      updatePresence(card, device);
    },
  });
}
