const byId = id => document.getElementById(id);
const url = byId("url");
const secret = byId("secret");
const status = byId("status");
const toggle = byId("toggle");
const approvedTabs = byId("approvedTabs");
const feedback = byId("feedback");
const labels = {
  disconnected: "Off", connecting: "Connecting", connected: "Connected", reconnecting: "Reconnecting",
};
let initialized = false;
let busy = false;
let enabled = false;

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
  enabled = data.enabled;
  secret.placeholder = data.hasSecret ? "Saved for the configured URL" : "At least 16 characters";
  status.textContent = labels[data.state];
  status.dataset.state = data.state;
  status.title = data.detail;
  toggle.disabled = busy;
  toggle.textContent = enabled ? "Turn off" : "Turn on";
  toggle.setAttribute("aria-pressed", String(enabled));
  url.disabled = enabled;
  secret.disabled = enabled;
  approvedTabs.hidden = data.state !== "connected";
  approvedTabs.textContent = data.approvedTabs + (data.approvedTabs === 1 ? " web tab connected" : " web tabs connected");
}

byId("connection").addEventListener("submit", async event => {
  event.preventDefault();
  if (busy) return;
  busy = true;
  toggle.disabled = true;
  showFeedback("");
  try {
    if (enabled) {
      await send("disconnect");
    } else {
      await send("connect", {url: url.value.trim(), secret: secret.value});
      secret.value = "";
    }
  } catch (error) {
    showFeedback(error.message);
  } finally {
    busy = false;
    await refresh().catch(error => showFeedback(error.message));
  }
});

const poll = () => refresh().catch(error => showFeedback(error.message));
void poll();
setInterval(poll, 750);
