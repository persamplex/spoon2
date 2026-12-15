// Keep the DOM stable until drop so pointer capture survives touch scrolling.
export function enableOrdering(list, move) {
  const index = row => Array.prototype.indexOf.call(list.children, row);
  return function attach(row, label) {
    let grip = row.querySelector(".grip");
    if (!grip) {
      grip = document.createElement("button");
      grip.type = "button";
      grip.className = "grip";
      grip.textContent = "⠿";
      grip.title = "Drag or use ↑ ↓ to set priority. First rule wins.";
      row.prepend(grip);
    }
    grip.setAttribute("aria-label", "Reorder " + label);
    grip.onkeydown = event => {
      const delta = {ArrowUp:-1, ArrowDown:1}[event.key];
      if (!delta) return;
      event.preventDefault();
      const from = index(row);
      if (list.children[from + delta]) {
        move(from, from + delta);
        grip.focus();
      }
    };
    grip.onpointerdown = event => {
      if (!event.isPrimary || event.button !== 0) return;
      grip.setPointerCapture(event.pointerId);
      row.classList.add("moving");
      const from = index(row);
      let target = row;
      grip.onpointermove = e => {
        target.classList.remove("before", "after");
        const rows = [...list.children];
        target = rows.find(node => e.clientY < node.getBoundingClientRect().bottom) || rows.at(-1);
        if (row !== target) target.classList.add(index(target) < from ? "before" : "after");
        target.scrollIntoView({block:"nearest", behavior:"instant"});
      };
      grip.onpointerup = grip.onlostpointercapture = e => {
        grip.onpointermove = grip.onpointerup = grip.onlostpointercapture = null;
        row.classList.remove("moving");
        target.classList.remove("before", "after");
        if (e.type === "pointerup" && target !== row && row.isConnected) move(from, index(target));
      };
    };
  };
}
