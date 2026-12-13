import {projectEvent, projectResult, validMethod} from "./diagnostics.js";

const isWebTab = (tab, url) => tab?.id !== undefined && !tab.incognito &&
  tab.status === "complete" && !tab.pendingUrl && /^https?:\/\//i.test(url ?? "");

export class Sessions {
  #byId = new Map();
  #byTab = new Map();
  #send;
  #online;

  constructor(send, online) {
    this.#send = send;
    this.#online = online;
    chrome.debugger.onDetach.addListener(({tabId}) => this.detachTab(tabId, "debugger_detached", false));
    chrome.debugger.onEvent.addListener((source, method, params) => {
      const session = this.#byTab.get(source.tabId);
      const event = projectEvent(method, params);
      if (session?.active && !source.sessionId && event) {
        this.#send({type: "event", sessionId: session.id, method, params: event});
      }
    });
    chrome.tabs.onUpdated.addListener((tabId, change) => {
      if (change.status === "loading" || change.url !== undefined) {
        void this.detachTab(tabId, "navigation");
      }
    });
    chrome.tabs.onRemoved.addListener(tabId => this.detachTab(tabId, "tab_closed", false));
    chrome.tabs.onReplaced.addListener((_added, removed) =>
      this.detachTab(removed, "tab_replaced", false));
  }

  list() {
    return [...this.#byId.values()].map(({id, tabId}) => ({id, tabId}));
  }

  async attachActiveTab() {
    const connection = this.#requireConnection();
    const [tab] = await chrome.tabs.query({active: true, lastFocusedWindow: true});
    if (!isWebTab(tab, tab?.url)) {
      throw new Error("Open a fully loaded HTTP or HTTPS tab to approve it.");
    }
    await this.#attach(tab.id, connection);
  }

  async attachAllTabs() {
    const connection = this.#requireConnection();
    const [tabs, targets] = await Promise.all([
      chrome.tabs.query({status: "complete"}),
      chrome.debugger.getTargets(),
    ]);
    const pageUrls = new Map(targets.filter(target => target.type === "page" &&
      target.tabId !== undefined).map(target => [target.tabId, target.url]));
    let attached = 0;
    let skipped = 0;
    for (const tab of tabs) {
      if (connection !== this.#online()) throw new Error("The connection changed. Approve the tabs again.");
      if (!isWebTab(tab, pageUrls.get(tab.id)) || this.#byTab.get(tab.id)?.active) continue;
      try {
        await this.#attach(tab.id, connection);
        attached++;
      } catch {
        skipped++;
      }
    }
    if (connection !== this.#online()) throw new Error("The connection changed. Approve the tabs again.");
    return {attached, skipped};
  }

  #requireConnection() {
    const connection = this.#online();
    if (!connection) throw new Error("Connect to the server first.");
    return connection;
  }

  async #attach(tabId, connection) {
    if (connection !== this.#online()) throw new Error("The connection changed. Approve the tab again.");
    if (this.#byTab.has(tabId)) throw new Error("This tab already has a session.");
    const session = {id: crypto.randomUUID(), tabId, active: false, pending: false};
    this.#byTab.set(tabId, session);
    session.attach = chrome.debugger.attach({tabId}, "1.3");
    try {
      await session.attach;
      if (session.closing) throw new Error("Approval expired. Approve the tab again.");
      session.active = true;
      this.#byId.set(session.id, session);
      this.#send({type: "session.opened", sessionId: session.id});
    } catch (error) {
      if (!session.closing) this.#byTab.delete(tabId);
      throw error;
    }
  }

  detachTab(tabId, reason, detachDebugger = true) {
    const session = this.#byTab.get(tabId);
    if (!session) return;
    if (session.closing) return session.closing;
    session.closing = this.#detach(session, detachDebugger);
    if (session.active) {
      session.active = false;
      this.#byId.delete(session.id);
      this.#send({type: "session.closed", sessionId: session.id, reason});
    }
    return session.closing;
  }

  async #detach(session, detachDebugger) {
    try {
      await session.attach;
      if (detachDebugger) await chrome.debugger.detach({tabId: session.tabId});
    } catch {
      // Chrome may already have detached or closed the target.
    } finally {
      this.#byTab.delete(session.tabId);
    }
  }

  detach(id) {
    const session = this.#byId.get(id);
    return session && this.detachTab(session.tabId, "user");
  }

  revokeAll() {
    for (const tabId of this.#byTab.keys()) void this.detachTab(tabId, "connection_ended");
  }

  async command({sessionId, method, params}) {
    const session = this.#byId.get(sessionId);
    if (!session) return {error: {code: "SESSION_UNAVAILABLE"}};
    if (!validMethod(method, params)) return {error: {code: "METHOD_OR_PARAMS_DENIED"}};
    if (session.pending) return {error: {code: "SESSION_BUSY"}};

    session.pending = true;
    try {
      const result = await chrome.debugger.sendCommand({tabId: session.tabId}, method, {});
      return session.active ? {result: projectResult(method, result)} :
        {error: {code: "SESSION_UNAVAILABLE"}};
    } catch {
      return {error: {code: session.active ? "CDP_COMMAND_FAILED" : "SESSION_UNAVAILABLE"}};
    } finally {
      session.pending = false;
    }
  }
}
