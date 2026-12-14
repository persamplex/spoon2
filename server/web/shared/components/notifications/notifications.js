/* From Uiverse.io by xerith_8140 - https://uiverse.io/xerith_8140/stupid-panther-7
MIT License, Copyright (c) xerith_8140 (Xerith) */
export function createNotificationCenter(host = document.body) {
  "use strict";
  const paths = {
    success: "M8.5 11.5 11 14l4-4m6 2a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
    info: "M10 11h2v5m-2 0h4m-2.592-8.5h.01M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
    warning: "M12 13V8m0 8h.01M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
    error: "m15 9-6 6m0-6 6 6m6-3a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
    default: "M21 13v-2a1 1 0 0 0-1-1h-.757l-.707-1.707.535-.536a1 1 0 0 0 0-1.414l-1.414-1.414a1 1 0 0 0-1.414 0l-.536.535L14 4.757V4a1 1 0 0 0-1-1h-2a1 1 0 0 0-1 1v.757l-1.707.707-.536-.535a1 1 0 0 0-1.414 0L4.929 6.343a1 1 0 0 0 0 1.414l.536.536L4.757 10H4a1 1 0 0 0-1 1v2a1 1 0 0 0 1 1h.757l.707 1.707-.535.536a1 1 0 0 0 0 1.414l1.414 1.414a1 1 0 0 0 1.414 0l.536-.535 1.707.707V20a1 1 0 0 0 1 1h2a1 1 0 0 0 1-1v-.757l1.707-.708.536.536a1 1 0 0 0 1.414 0l1.414-1.414a1 1 0 0 0 0-1.414l-.535-.536.707-1.707H20a1 1 0 0 0 1-1ZM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z",
    close: "M6 18 17.94 6M18 18 6.06 6"
  };
  function icon(path) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg","svg");
    svg.setAttribute("viewBox","0 0 24 24");
    svg.setAttribute("fill","none"); svg.setAttribute("aria-hidden","true");
    const p = document.createElementNS(svg.namespaceURI,"path");
    for (const [k,v] of Object.entries({d:path,stroke:"currentColor","stroke-width":"2","stroke-linecap":"round","stroke-linejoin":"round"})) p.setAttribute(k,v);
    svg.append(p); return svg;
  }
  class NotificationCenter {
    show(message, type = "default", duration = 5000) {
      if (!Object.hasOwn(paths, type) || type === "close") type = "default";
      let stack = host.querySelector(":scope > .spoon-notifications");
      if (!stack) {
        stack = document.createElement("ul"); stack.className = "spoon-notifications";
        stack.setAttribute("aria-live","polite"); host.append(stack);
      }
      const item = document.createElement("li"); item.className = "notice"; item.dataset.type = type;
      const content = document.createElement("div"); content.className = "notice-content";
      const text = document.createElement("span"); text.className = "notice-text"; text.textContent = String(message);
      content.append(icon(paths[type]),text);
      const close = document.createElement("button"); close.type = "button"; close.className = "notice-close";
      close.setAttribute("aria-label","Dismiss notification"); close.append(icon(paths.close));
      item.append(content,close); stack.append(item);
      let timer;
      let closing = false;
      const dismiss = () => {
        if (closing) return;
        closing = true;
        clearTimeout(timer);
        item.classList.add("notice-exiting");
        item.addEventListener("animationend", event => {
          if (event.animationName === "spoon-notice-exit") item.remove();
        });
        setTimeout(() => item.remove(), 350);
      };
      close.addEventListener("click",dismiss);
      if (Number.isFinite(duration) && duration > 0) {
        const progress = document.createElement("div"); progress.className = "notice-progress";
        progress.style.setProperty("--duration",duration+"ms"); item.append(progress);
        timer = setTimeout(dismiss,duration);
      }
      return dismiss;
    }
  }
  const center = new NotificationCenter();
  return center.show.bind(center);
}
