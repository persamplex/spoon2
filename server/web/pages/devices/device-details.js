import { mountSites } from "./sites.js";
import { createDeviceList, deviceKind, deviceName, updatePresence } from "./device-list.js";

export function mountDeviceDetails(root, lifetime, motion, trail, setListActions) {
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
  const listeners = { signal: lifetime };
  const lookup = id => devices.find(device => device.id === id);
  const cardFor = id => [...list.children].find(card => card.dataset.deviceId === id);
  let devices = [];
  let selected;
  let navigation;

  let siteView = null;
  const sites = mountSites(root, lifetime, openSiteView);
  const surface = () => siteView === "" ? sites.form : siteView ? sites.settings : detail;

  async function openSiteView(view, after = () => {}) {
    if (!selected || navigation || view === siteView) return;
    const run = Symbol();
    navigation = run;
    const previous = siteView;
    try {
      await motion.run(() => {
        if (!lookup(selected)) return;
        siteView = view;
        sites.reset();
        paint();
        after();
        const focus = view === "" ? sites.input : view ? heading : sites.buttonFor(previous);
        focus.focus({ preventScroll: true });
        navigation = undefined;
      }, {
        header, outgoing: surface(), incoming: surface, direction: view === null ? -1 : 1,
        source: view === null ? surface() : sites.buttonFor(view),
        destination: () => view === null ? sites.buttonFor(previous) : surface(),
      });
    } finally {
      if (navigation === run) navigation = undefined;
    }
  }

  function paint(enabled = true) {
    const device = lookup(selected);
    if (!device) siteView = null;
    void sites.select(device?.registered ? device.id : undefined);
    sites.show(siteView);
    list.hidden = !enabled || Boolean(device);
    detail.hidden = tools.hidden = !device || siteView !== null;
    status.hidden = Boolean(device);
    setListActions(enabled && !device);
    const title = siteView === "" ? "Add site" : siteView ? new URL(siteView).host :
      device ? deviceName(device) : "Devices";
    const path = [["Home", () => location.hash = "home"], ["Devices", () => navigate()]];
    if (device) path.push([deviceName(device), () => openSiteView(null)]);
    if (siteView !== null) path.push([title]);
    trail(enabled ? path : []);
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
    const outgoing = previous ? surface() : list;
    const sourceCard = cardFor(id)?.querySelector(".device-open");
    try {
      await motion.run(() => {
        if (siteView !== null) sites.reset();
        siteView = null;
        selected = id && lookup(id) ? id : undefined;
        paint();
        const focus = selected ? back : cardFor(previous)?.querySelector("button") ?? heading;
        focus.focus({ preventScroll: true });
        navigation = undefined;
      }, {
        outgoing,
        header,
        direction: previous ? -1 : 1,
        source: previous ? outgoing : sourceCard,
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
    surface: () => selected ? surface() : list,
    back: () => siteView !== null ? openSiteView(null) : navigate(),
    render(items) {
      devices = items;
      if (selected && !lookup(selected) && !navigation) void navigate();
      else paint();
    },
    reset() {
      navigation = undefined;
      selected = undefined;
      devices = [];
      paint(false);
    },
  };
}
