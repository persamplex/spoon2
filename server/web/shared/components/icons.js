const paths = {
  home: "M3 11 12 3l9 8M5 10v11h5v-7h4v7h5V10",
  devices: "M3 4h18v13H3zM12 17v4m-5 0h10",
  playground: "M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2h-8l-5 3v-3H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2ZM10 8l5 3-5 3z",
  settings: "M3 6h4m4 0h10M3 18h10m4 0h4M7 6a2 2 0 1 0 4 0 2 2 0 1 0-4 0M13 18a2 2 0 1 0 4 0 2 2 0 1 0-4 0M3 12h10m4 0h4M13 12a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
  api: "M7 6l-5 6 5 6m10-12 5 6-5 6M14 3l-4 18",
  send: "M12 20V4m-7 7 7-7 7 7",
  down: "M12 4v16m-7-7 7 7 7-7",
  copy: "M9 9h12v12H9zM15 6V3H3v12h3",
  add: "M12 5v14M5 12h14",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
  lock: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v3",
  key: "M13 14a6 6 0 1 0-3-3L3 18v3h4v-3h3zM16 8h.1",
  trash: "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
  models: "M12 3 2 8l10 5 10-5-10-5ZM2 12l10 5 10-5M2 16l10 5 10-5",
  logs: "M5 3h14v18H5zM8 8h8M8 12h8M8 16h4",
  thinking: "M9 18h6m-5 3h4M9 15c0-2-4-3-4-7a7 7 0 1 1 14 0c0 4-4 5-4 7M12 15V9m-2-1 2 2 2-2",
  chat: "M6 4h12a3 3 0 0 1 3 3v8a3 3 0 0 1-3 3h-7l-6 3v-3a3 3 0 0 1-2-3V7a3 3 0 0 1 3-3ZM8 9h8m-8 4h5",
  alert: "M10.3 4a2 2 0 0 1 3.4 0l8 14a2 2 0 0 1-1.7 3H4a2 2 0 0 1-1.7-3ZM12 9v5m0 3h.01",
  link: "M10 14l4-4M7 11l-2 2a4.25 4.25 0 1 0 6 6l2-2m4-4 2-2a4.25 4.25 0 1 0-6-6l-2 2",
  scan: "M3 9V4h5m8 0h5v5M3 15v5h5m8 0h5v-5M2 12h20",
};

export function decorateButtons(root) {
  for (const button of root.querySelectorAll("[data-icon]")) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(svg.namespaceURI, "path");
    path.setAttribute("d", paths[button.dataset.icon]);
    svg.append(path);
    button.prepend(svg);
  }
}
