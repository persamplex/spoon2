import { createCardList } from "../../shared/components/cards.js";

const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

export function createDeviceList(list, template) {
  let canManage;
  const render = createCardList(list, {
    key: device => device.id,
    create: () => template.content.firstElementChild.cloneNode(true),
    update(card, device) {
      card.querySelector("strong").textContent = device.name ??
        (device.kind === "windows_bridge" ? "Windows bridge" : "Chrome extension");
      const badge = card.querySelector("[data-presence]");
      badge.textContent = device.online ? "Online" : "Offline";
      badge.classList.toggle("online", device.online);
      card.querySelector(".device-id").textContent = device.id;
      const time = card.querySelector("time");
      time.dateTime = device.last_seen ?? "";
      time.textContent = device.last_seen
        ? "Last heartbeat · " + dateFormat.format(new Date(device.last_seen)) : "No heartbeat yet";
      const reveal = card.querySelector("[data-reveal]");
      reveal.dataset.reveal = device.id;
      reveal.hidden = !(canManage && device.registered);
    },
  });
  return (devices, admin = false) => {
    canManage = admin;
    render(devices);
  };
}
