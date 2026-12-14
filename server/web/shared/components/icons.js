const paths = {
  add: "M12 5v14M5 12h14",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
  lock: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v3",
  key: "M13 14a6 6 0 1 0-3-3L3 18v3h4v-3h3zM16 8h.1",
  trash: "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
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
