import {Sessions} from "./sessions.js";
import {TabActions} from "./tab-actions.js";
import {Transport, endpoint} from "./transport.js";

const alarmName = "connection-watchdog";
const sessions = new Sessions(message => transport.send(message), () => transport.connection);
const transport = new Transport(() => {
  sessions.revokeAll();
  tabs.reset();
  clearTimeout(approvalTimer);
  approvalTimer = undefined;
}, message => message.type === "tab.open" ? tabs.open(message) : sessions.command(message), () => {
  tabs.setAllowed(true);
  queueApproval();
});
const tabs = new TabActions(transport);
let config = {};
let approvalTimer;

function queueApproval() {
  if (!transport.connection || approvalTimer !== undefined) return;
  approvalTimer = setTimeout(() => {
    approvalTimer = undefined;
    if (transport.connection) void sessions.attachAllTabs().catch(() => {});
  }, 200);
}

chrome.tabs.onUpdated.addListener((_tabId, change) => {
  if (change.status === "complete") queueApproval();
});

function start() {
  transport.start(config);
  void chrome.alarms.create(alarmName, {periodInMinutes: 0.5});
}

const ready = (async () => {
  await chrome.storage.local.setAccessLevel({accessLevel: "TRUSTED_CONTEXTS"});
  ({config = {}} = await chrome.storage.local.get("config"));
  if (config.enabled && config.unifiedAccess) start();
})();

chrome.alarms.onAlarm.addListener(({name}) => {
  if (name === alarmName) void ready.then(() => transport.ensure());
});
chrome.runtime.onStartup.addListener(() => {
  void ready.then(() => transport.ensure());
});

async function handle(message) {
  await ready;
  switch (message?.action) {
    case "status":
      return {
        state: transport.state, enabled: Boolean(config.enabled && config.unifiedAccess),
        detail: transport.detail, url: config.url ?? "",
        hasSecret: Boolean(config.secret), approvedTabs: sessions.count,
      };
    case "connect": {
      const url = endpoint(message.url);
      const secret = message.secret || (url === config.url ? config.secret : "");
      if (typeof secret !== "string" || secret.length < 16 || secret.length > 512) {
        throw new Error("Enter a secret between 16 and 512 characters.");
      }
      config = {url, secret, enabled: true, unifiedAccess: true};
      const saved = chrome.storage.local.set({config});
      sessions.clearCanceled();
      start();
      await saved;
      return {};
    }
    case "disconnect":
      transport.stop();
      config = {...config, enabled: false};
      await Promise.all([chrome.storage.local.set({config}), chrome.alarms.clear(alarmName)]);
      return {};
    default:
      throw new Error("Unknown action.");
  }
}

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (sender.url !== chrome.runtime.getURL("popup.html")) return;
  handle(message).then(result => respond({ok: true, ...result}),
    error => respond({ok: false, error: error.message}));
  return true;
});
