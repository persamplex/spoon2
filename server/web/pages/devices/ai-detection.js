const stages = {
  checking: [1, "Checking verified sites and online devices…"],
  scanning: [2, "Finding visible controls on the page…"],
  sending: [3, "Sending control details through Auto…"],
  reading: [4, "Details sent. AI is analyzing the controls…"],
  validating: [5, "Checking the suggestions against the live page…"],
  checking_levels: [6, "Verifying the three Thinking levels in the browser…"],
  opening: [6, "Opening the suggested menu…"],
  retry_ai_invalid: [5, "Invalid response. Checking control IDs and types again…"],
  retry_ai_empty: [5, "No usable options. Looking for hidden menus…"],
  retry_ai_changed: [5, "Page changed. Refreshing the list of controls…"],
  retry_ai_partial: [5, "Some controls were missed. Checking the full set…"],
  rescanning: [2, "Reading the newly visible controls…"],
};
const messages = {
  ai_unverified: "AI Detection needs a verified chat site. Add a site and pass its final Chat test first.",
  ai_offline: "Connect a device with a verified chat site to use AI Detection.",
  offline: "Connect the target device first.",
  thinking_unavailable: "The model list is covering the Thinking control. Close the menu and try again.",
  browser_busy: "The browser is busy. Try again shortly.",
  multiple_tabs: "Close duplicate tabs for this website and try again.",
  ai_partial: "AI could not verify the full set of controls. Try manual detection.",
  ai_empty: "No matching controls found. Make the relevant menu, reply or alert visible and try again.",
  ai_changed: "The page changed during detection. Reopen the site and try again.",
  ai_invalid: "AI returned an unusable selection. Try again or use manual detection.",
  ai_no_reply: "Auto sent the request but detected no reply. Check the provider’s answer selector and sign-in status.",
  ai_answer_incomplete: "The AI reply did not finish in time. No changes were saved.",
  ai_timeout: "Auto timed out waiting for the browser. No changes were saved.",
  ai_request_failed: "Auto could not finish the request. Check the verified chat site and its connection.",
};

export function mountDetection(dialog, request, context, apply, notify) {
  const button = dialog.querySelector("[data-ai-detect]");
  button.title = "Send control types and keyword hints to a verified site via Auto";
  button.onclick = async () => {
    const {url, kind} = context();
    if (!url || button.disabled) return;
    const task = new AbortController();
    const modal = document.createElement("dialog");
    modal.className = "panel-dialog ai-progress";
    modal.setAttribute("aria-label", "AI Detection");
    modal.innerHTML = `<header class="card-heading"><strong>AI Detection</strong><small></small></header>
      <progress max="6" aria-label="Detection progress"></progress>
      <p role="status"></p><button type="button">Cancel</button>`;
    dialog.append(modal);
    const cancel = () => task.abort();
    modal.querySelector("button").onclick = cancel;
    modal.oncancel = cancel;
    dialog.addEventListener("close", cancel);
    let pass = 1, retry = 0, reason = "";
    function update(stage) {
      if (!Object.hasOwn(stages, stage)) return;
      if (stage === "rescanning") pass++;
      const [step, text] = stages[stage];
      if (stage.startsWith("retry_")) {
        retry++;
        reason = text.split(".")[0];
      }
      if (stage === "opening") reason = "";
      modal.querySelector("small").textContent = (reason ? "Retry " + retry + " of 2" : "Pass " + pass) +
        " · Step " + step + " of 6";
      modal.querySelector("progress").value = step;
      modal.querySelector("p").textContent = reason && !stage.startsWith("retry_") ?
        reason + ". " + (stage === "sending" ? "Sending updated controls and validation feedback…" : text) : text;
    }
    update("checking");
    modal.showModal();
    try {
      const result = await request("site-ai-detect", url, {kind}, 530000, task.signal, update);
      if (dialog.open && !task.signal.aborted && context().url === url) {
        modal.close();
        apply(result);
      }
    } catch (error) {
      if (dialog.open && !task.signal.aborted)
        notify(messages[error.message] || "Detection failed. Check the page and connection, then try again.", "error");
    } finally {
      dialog.removeEventListener("close", cancel);
      modal.close();
      modal.remove();
    }
  };
}
