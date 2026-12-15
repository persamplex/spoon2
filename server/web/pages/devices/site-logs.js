import { createCardList } from "../../shared/components/cards.js";

const format = new Intl.DateTimeFormat(undefined, {dateStyle:"medium", timeStyle:"medium"});
const labels = {
  menu_timeout: "Recording timed out after 45 seconds",
  option_missing: "Menu step unavailable",
  ambiguous_selector: "Could not identify a unique option",
  cancelled: "Recording cancelled",
  ok: "Success",
};

export function mountLogs(root, request) {
  const panel = root.querySelector("#site-logs");
  const list = panel.querySelector("ol");
  const status = panel.querySelector("p");
  const refresh = panel.querySelector("[data-refresh]");
  let url, pending;
  const render = createCardList(list, {
    key: entry => entry.trace_id,
    create: () => panel.querySelector("template").content.firstElementChild.cloneNode(true),
    update(row, entry) {
      const [title, time, result, id] = row.children;
      title.textContent = [entry.kind, entry.event].filter(Boolean).join(" · ").replaceAll("-", " ");
      time.dateTime = entry.time;
      time.textContent = format.format(new Date(entry.time));
      result.textContent = labels[entry.outcome] || entry.outcome.replaceAll("_", " ");
      row.dataset.ok = entry.outcome === "ok";
      id.textContent = entry.trace_id.slice(0, 10);
      id.title = entry.trace_id;
    },
  });
  async function load() {
    pending?.abort();
    const task = pending = new AbortController();
    refresh.disabled = true;
    status.textContent = "Loading…";
    try {
      const {logs} = await request("site-logs", url, {}, 8000, task.signal);
      if (task.signal.aborted) return;
      render(logs);
      list.scrollTop = 0;
      status.textContent = logs.length ? logs.length + " of 50 · Newest first · Local time" : "No activity recorded yet.";
    } catch {
      if (!task.signal.aborted) status.textContent = "Could not load activity. Try Refresh.";
    } finally {
      if (pending === task) refresh.disabled = false;
    }
  }
  root.querySelector("[data-logs]").onclick = () => {
    render([]);
    panel.showModal();
    load();
  };
  refresh.onclick = load;
  panel.querySelector("[data-close]").onclick = () => panel.close();
  panel.onclose = () => pending?.abort();
  return site => {
    if (site !== url) panel.close();
    url = site;
  };
}
