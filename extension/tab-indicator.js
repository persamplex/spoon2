function showActivity(phase) {
  const key = Symbol.for("spoon2.tab-activity");
  const current = globalThis[key];
  if (phase === "clear") {
    current?.clear();
    return;
  }
  if (phase === "finish" && !current) return;

  if (current) clearTimeout(current.timer);
  const title = current && document.title === current.marked ? current.title : document.title;
  const marked = "🟢 " + (title || "Spoon2");
  const clear = () => {
    clearTimeout(globalThis[key]?.timer);
    if (document.title === marked) document.title = title;
    delete globalThis[key];
  };

  document.title = marked;
  globalThis[key] = {title, marked, clear, timer: setTimeout(clear, phase === "begin" ? 8000 : 1800)};
}

export async function markTab(target, phase) {
  const expression = "(" + showActivity.toString() + ")(" + JSON.stringify(phase) + ")";
  try {
    await chrome.debugger.sendCommand(target, "Runtime.evaluate", {
      expression,
      silent: true,
      returnByValue: true,
    });
  } catch {
    // The marker is optional if Chrome is navigating or has detached the debugger.
  }
}

export async function markNewTab(tabId) {
  const target = {tabId};
  try {
    await chrome.debugger.attach(target, "1.3");
  } catch {
    return;
  }
  try {
    await markTab(target, "begin");
    await markTab(target, "finish");
  } finally {
    await chrome.debugger.detach(target).catch(() => {});
  }
}
