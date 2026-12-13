import {Sessions} from "./sessions.js";
import {Transport, endpoint} from "./transport.js";

const alarmName = "connection-watchdog";
const sessions = new Sessions(message => transport.send(message), () => transport.connection);
const transport = new Transport(() => sessions.revokeAll(), message => sessions.command(message));
let config = {};

function start() {
  transport.start(config);
  void chrome.alarms.create(alarmName, {periodInMinutes: 0.5});
}

const ready = (async () => {
  await chrome.storage.local.setAccessLevel({accessLevel: "TRUSTED_CONTEXTS"});
  ({config = {}} = await chrome.storage.local.get("config"));
  if (config.enabled) start();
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
        state: transport.state, detail: transport.detail, url: config.url ?? "",
        hasSecret: Boolean(config.secret), sessions: sessions.list(),
      };
    case "connect": {
      const url = endpoint(message.url);
      const secret = message.secret || (url === config.url ? config.secret : "");
      if (typeof secret !== "string" || secret.length < 16 || secret.length > 512) {
        throw new Error("Enter a secret between 16 and 512 characters.");
      }
      config = {url, secret, enabled: true};
      const saved = chrome.storage.local.set({config});
      start();
      await saved;
      return {};
    }
    case "disconnect":
      transport.stop();
      config = {...config, enabled: false};
      await Promise.all([chrome.storage.local.set({config}), chrome.alarms.clear(alarmName)]);
      return {};
    case "attach":
      await sessions.attachActiveTab();
      return {};
    case "attachAll":
      return sessions.attachAllTabs();
    case "detach":
      await sessions.detach(message.id);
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
