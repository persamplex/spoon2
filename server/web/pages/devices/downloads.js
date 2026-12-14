export function mountDownloads(root, lifetime) {
  const button = root.querySelector("#download");
  const dialog = root.querySelector("#download-dialog");
  button.addEventListener("click", () => dialog.showModal(), { signal: lifetime });
  dialog.querySelector("[data-close-download]").addEventListener("click", () => dialog.close(), { signal: lifetime });
  return function setEnabled(enabled) {
    button.hidden = !enabled;
    if (!enabled && dialog.open) dialog.close();
  };
}
