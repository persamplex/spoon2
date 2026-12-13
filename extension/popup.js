const byId = id => document.getElementById(id);
const url = byId("url");
const secret = byId("secret");
const status = byId("status");
const sessions = byId("sessions");
const feedback = byId("feedback");
const tabActions = byId("tabActions");
const approvalResult = byId("approvalResult");
const labels = {
  disconnected: "Disconnected", connecting: "Connecting",
  connected: "Connected", reconnecting: "Reconnecting",
};
let initialized = false;
let busy = false;
let lastSessions;

async function send(action, values = {}) {
  const response = await chrome.runtime.sendMessage({action, ...values});
  if (!response?.ok) throw new Error(response?.error ?? "Extension worker unavailable.");
  return response;
}

function showFeedback(message) {
  feedback.textContent = message;
  feedback.hidden = !message;
}

async function refresh() {
  const data = await send("status");
  if (!initialized) {
    url.value = data.url;
    initialized = true;
  }
  secret.placeholder = data.hasSecret ? "Saved for the configured URL" : "At least 16 characters";
  status.textContent = labels[data.state];
  status.dataset.state = data.state;
  status.title = data.detail;
  tabActions.checked = data.tabActions;
  tabActions.disabled = busy || data.state !== "connected";
  byId("connect").disabled = busy;
  byId("attach").disabled = byId("attachAll").disabled = busy || data.state !== "connected";
  if (data.state !== "connected") approvalResult.hidden = true;
  byId("disconnect").disabled = data.state === "disconnected";
  const current = JSON.stringify(data.sessions);
  if (current === lastSessions) return;
  lastSessions = current;
  sessions.replaceChildren(...data.sessions.map(({id, tabId}) => {
    const row = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "Detach";
    button.addEventListener("click", () => run("detach", {id}));
    row.append("Tab " + tabId, button);
    return row;
  }));
}

async function run(action, values) {
  if (busy && action !== "disconnect") return;
  busy = true;
  byId("connect").disabled = true;
  byId("attach").disabled = byId("attachAll").disabled = true;
  approvalResult.hidden = true;
  showFeedback("");
  try {
    const result = await send(action, values);
    if (action === "attachAll") {
      const count = result.attached;
      const skipped = result.skipped ? " " + result.skipped + " eligible tabs could not be attached." : "";
      approvalResult.textContent = count + (count === 1 ? " new tab approved." : " new tabs approved.") + skipped;
      approvalResult.hidden = false;
    }
    if (action === "connect") secret.value = "";
  } catch (error) {
    showFeedback(error.message);
  } finally {
    busy = false;
    await refresh().catch(error => showFeedback(error.message));
  }
}

byId("connection").addEventListener("submit", event => {
  event.preventDefault();
  void run("connect", {url: url.value.trim(), secret: secret.value});
});
tabActions.addEventListener("change", () => run("tabActions", {enabled: tabActions.checked}));
byId("attachAll").addEventListener("click", () => run("attachAll"));
byId("attach").addEventListener("click", () => run("attach"));
byId("disconnect").addEventListener("click", () => run("disconnect"));
const poll = () => refresh().catch(error => showFeedback(error.message));
void poll();
setInterval(poll, 750);
