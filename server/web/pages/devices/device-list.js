const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
const labels = { windows_bridge: "Windows bridge", chrome_extension: "Chrome extension" };

export function renderDevices(list, template, devices) {
  const items = devices.map(device => {
    const item = template.content.cloneNode(true);
    item.querySelector("strong").textContent = labels[device.kind] ?? "Device";
    item.querySelector(".device-id").textContent = device.id;
    const time = item.querySelector("time");
    time.dateTime = device.connected_at;
    time.textContent = "Connected · " + dateFormat.format(new Date(device.connected_at));
    return item;
  });
  list.replaceChildren(...items);
}
