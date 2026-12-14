import { createViewTransition } from "../../shared/motion/view-transition.js";
import { createDeviceList, deviceKind, deviceName, updatePresence } from "./device-list.js";

export function mountDeviceDetails(root, lifetime, setListActions) {
  const list = root.querySelector("#devices");
  const detail = root.querySelector("#device-detail");
  const tools = root.querySelector("#device-tools");
  const registeredTools = tools.querySelector("[data-registered-tools]");
  const back = root.querySelector("#device-back");
  const heading = root.querySelector("#page-title");
  const header = heading.closest(".page-header");
  const status = root.querySelector("#status");
  const kind = detail.querySelector("[data-device-kind]");
  const renderCards = createDeviceList(list, root.querySelector("#device-template"));
  const motion = createViewTransition(lifetime);
  const listeners = { signal: lifetime };
  const lookup = id => devices.find(device => device.id === id);
  const cardFor = id => [...list.children].find(card => card.dataset.deviceId === id);
  let devices = [];
  let selected;
  let navigation;

  detail.querySelector(".device-boxes").append(
    ...Array.from({ length: 12 }, () => {
      const placeholder = document.createElement("li");
      placeholder.setAttribute("aria-hidden", "true");
      return placeholder;
    }),
  );

  function paint(enabled = true) {
    const device = lookup(selected);
    list.hidden = Boolean(device);
    detail.hidden = tools.hidden = !device;
    status.hidden = Boolean(device);
    setListActions(enabled && !device);
    const title = device ? deviceName(device) : "Devices";
    if (heading.textContent !== title) {
      heading.textContent = title;
      document.title = title + " · Spoon2";
    }
    if (!device) {
      delete tools.dataset.deviceId;
      delete tools.dataset.deviceName;
      renderCards(devices);
      return;
    }
    kind.textContent = deviceKind(device);
    tools.dataset.deviceId = device.id;
    tools.dataset.deviceName = title;
    registeredTools.hidden = !device.registered;
    updatePresence(detail, device);
  }

  async function navigate(id) {
    if (navigation || (id && !lookup(id))) return;
    const run = Symbol();
    navigation = run;
    const previous = selected;
    const sourceCard = cardFor(id)?.querySelector(".device-open");
    try {
      await motion.run(() => {
        selected = id && lookup(id) ? id : undefined;
        paint();
        const focus = selected ? back : cardFor(previous)?.querySelector("button") ?? heading;
        focus.focus({ preventScroll: true });
      }, {
        outgoing: previous ? detail : list,
        header,
        source: previous ? detail : sourceCard,
        destination: () => selected ? detail : cardFor(previous)?.querySelector(".device-open"),
        incoming: () => selected ? detail : list,
      });
    } finally {
      if (navigation === run) navigation = undefined;
    }
  }

  list.addEventListener("click", event => {
    const button = event.target.closest("[data-open-device]");
    if (button) void navigate(button.closest(".device").dataset.deviceId);
  }, listeners);
  back.addEventListener("click", () => void navigate(), listeners);

  return {
    render(items) {
      devices = items;
      if (selected && !lookup(selected) && !navigation) void navigate();
      else paint();
    },
    reset() {
      motion.cancel();
      navigation = undefined;
      selected = undefined;
      devices = [];
      paint(false);
    },
  };
}
