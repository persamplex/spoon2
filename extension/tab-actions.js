import {markNewTab} from "./tab-indicator.js";

export class TabActions {
  #transport;
  #allowed = false;
  #busy = false;
  #lastOpened = 0;

  constructor(transport) {
    this.#transport = transport;
  }

  setAllowed(value) {
    this.#allowed = value && Boolean(this.#transport.connection);
    this.#transport.send({type: "capabilities", openTab: this.#allowed});
  }

  reset() {
    this.#allowed = false;
  }

  async open(message) {
    const group = message.group;
    if (typeof group !== "string" || !group.trim() || Array.from(group).length > 40 ||
        /[\p{Cc}]/u.test(group) || Object.hasOwn(message, "url")) {
      return {error: {code: "INVALID_GROUP"}};
    }
    const connection = this.#transport.connection;
    const authorized = () => this.#allowed && connection === this.#transport.connection;
    if (!connection || !authorized()) return {error: {code: "TAB_ACTIONS_DISABLED"}};
    if (this.#busy || Date.now() - this.#lastOpened < 5000) return {error: {code: "TAB_ACTIONS_BUSY"}};

    this.#busy = true;
    let tab;
    try {
      const window = await chrome.windows.getLastFocused({windowTypes: ["normal"]});
      if (window.incognito || window.id === undefined || !authorized()) {
        return {error: {code: "TAB_ACTIONS_UNAVAILABLE"}};
      }
      const title = group.trim().normalize("NFC");
      const groups = await chrome.tabGroups.query({windowId: window.id});
      const existing = groups.find(group => group.title === title);
      if (!authorized()) return {error: {code: "TAB_ACTIONS_DISABLED"}};
      tab = await chrome.tabs.create({windowId: window.id, url: "about:blank", active: true});
      if (!authorized()) throw new Error();
      const groupId = await chrome.tabs.group(existing
        ? {tabIds: tab.id, groupId: existing.id} : {tabIds: tab.id});
      if (!existing) await chrome.tabGroups.update(groupId, {title});
      if (!authorized()) throw new Error();
      this.#lastOpened = Date.now();
      void markNewTab(tab.id);
      return {result: {group: title, reused: Boolean(existing)}};
    } catch {
      if (tab?.id !== undefined) await chrome.tabs.remove(tab.id).catch(() => {});
      return {error: {code: "TAB_OPEN_FAILED"}};
    } finally {
      this.#busy = false;
    }
  }
}
