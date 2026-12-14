import {markTab} from "./tab-indicator.js";
import {projectEvent, projectResult, validMethod} from "./diagnostics.js";

const isWebTab = (tab, url) => tab?.id !== undefined && !tab.incognito &&
  tab.status === "complete" && !tab.pendingUrl && /^https?:\/\//i.test(url ?? "");

export class Sessions {
  #byId = new Map();
  #byTab = new Map();
  #canceled = new Set();
  #send;
  #online;

  constructor(send, online) {
    this.#send = send;
    this.#online = online;
    chrome.debugger.onDetach.addListener(({tabId}, reason) => {
      if (reason === "canceled_by_user" && this.#byTab.get(tabId)?.active) this.#canceled.add(tabId);
      this.detachTab(tabId, "debugger_detached", false);
    });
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
    chrome.tabs.onRemoved.addListener(tabId => {
      this.#canceled.delete(tabId);
      this.detachTab(tabId, "tab_closed", false);
    });
    chrome.tabs.onReplaced.addListener((_added, removed) =>
      this.detachTab(removed, "tab_replaced", false));
  }

  get count() {
    return this.#byId.size;
  }

  clearCanceled() {
    this.#canceled.clear();
  }

  async attachAllTabs() {
    const connection = this.#requireConnection();
    const [tabs, targets] = await Promise.all([
      chrome.tabs.query({status: "complete"}),
      chrome.debugger.getTargets(),
    ]);
    const pageUrls = new Map(targets.filter(target => target.type === "page" &&
      target.tabId !== undefined).map(target => [target.tabId, target.url]));
    for (const tab of tabs) {
      if (connection !== this.#online()) throw new Error("The connection changed. Approve the tabs again.");
      if (!isWebTab(tab, pageUrls.get(tab.id)) || this.#canceled.has(tab.id)) continue;
      try {
        await this.#byTab.get(tab.id)?.closing;
        if (this.#byTab.has(tab.id)) continue;
        await this.#attach(tab.id, connection);
      } catch {
        // Chrome may reject individual targets, for example when DevTools owns them.
      }
    }
    if (connection !== this.#online()) throw new Error("The connection changed. Approve the tabs again.");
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
      if (detachDebugger) {
        const target = {tabId: session.tabId};
        if (session.hasIndicator) await markTab(target, "clear");
        await chrome.debugger.detach(target);
      }
    } catch {
      // Chrome may already have detached or closed the target.
    } finally {
      this.#byTab.delete(session.tabId);
    }
  }

  revokeAll() {
    for (const tabId of this.#byTab.keys()) void this.detachTab(tabId, "connection_ended");
  }

  async command({sessionId, method, params}) {
    const session = this.#byId.get(sessionId);
    if (!session) return {error: {code: "SESSION_UNAVAILABLE"}};
    if (!validMethod(method, params)) return {error: {code: "METHOD_OR_PARAMS_DENIED"}};
    if (session.pending) return {error: {code: "SESSION_BUSY"}};

    const target = {tabId: session.tabId};
    session.pending = true;
    session.hasIndicator = true;
    try {
      await markTab(target, "begin");
      if (!session.active) return {error: {code: "SESSION_UNAVAILABLE"}};
      const result = await chrome.debugger.sendCommand(target, method, {});
      return session.active ? {result: projectResult(method, result)} :
        {error: {code: "SESSION_UNAVAILABLE"}};
    } catch {
      return {error: {code: session.active ? "CDP_COMMAND_FAILED" : "SESSION_UNAVAILABLE"}};
    } finally {
      if (session.active) await markTab(target, "finish");
      session.pending = false;
    }
  }
}
