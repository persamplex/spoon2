export function breadcrumbs(nav) {
  let previous;
  return items => {
    const labels = items.map(([label]) => label).join("\0");
    if (previous === labels) return;
    previous = labels;
    nav.hidden = !items.length;
    nav.replaceChildren(...items.map(([label, go], index) => {
      const current = index === items.length - 1;
      const item = document.createElement(current ? "span" : "button");
      item.textContent = item.title = label;
      if (current) item.setAttribute("aria-current", "page");
      else {
        item.type = "button";
        item.onclick = go;
      }
      return item;
    }));
  };
}
