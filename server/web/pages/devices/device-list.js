import { createCardList } from "../../shared/components/cards.js";

const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
const labels = { windows_bridge: "Windows bridge", chrome_extension: "Chrome extension" };

export function createDeviceList(list, template) {
  return createCardList(list, {
    key: device => device.id,
    create: () => template.content.firstElementChild.cloneNode(true),
    update(card, device) {
      card.querySelector("strong").textContent = labels[device.kind] ?? "Device";
      card.querySelector(".device-id").textContent = device.id;
      const time = card.querySelector("time");
      time.dateTime = device.connected_at;
      time.textContent = "Connected · " + dateFormat.format(new Date(device.connected_at));
    },
  });
}
