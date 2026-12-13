const methods = new Set([
  "Page.enable", "Page.disable", "Performance.enable", "Performance.disable",
  "Performance.getMetrics",
]);
const events = new Set(["Page.domContentEventFired", "Page.loadEventFired"]);
const metrics = new Set([
  "Documents", "Frames", "JSEventListeners", "Nodes", "LayoutCount",
  "RecalcStyleCount", "LayoutDuration", "RecalcStyleDuration", "ScriptDuration",
  "TaskDuration", "JSHeapUsedSize", "JSHeapTotalSize", "DomContentLoaded",
  "NavigationStart",
]);

export function validMethod(method, params) {
  return methods.has(method) && (params === undefined ||
    (params !== null && typeof params === "object" &&
      !Array.isArray(params) && Object.keys(params).length === 0));
}

export function projectResult(method, result) {
  if (method !== "Performance.getMetrics") return {};
  return {
    metrics: (result?.metrics ?? []).filter(({name, value}) =>
      metrics.has(name) && Number.isFinite(value)).map(({name, value}) => ({name, value})),
  };
}

export function projectEvent(method, params) {
  if (method === "Performance.metrics" && Array.isArray(params?.metrics)) {
    return projectResult("Performance.getMetrics", params);
  }
  if (events.has(method) && Number.isFinite(params?.timestamp)) {
    return {timestamp: params.timestamp};
  }
}
