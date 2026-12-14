const motion = matchMedia("(prefers-reduced-motion: reduce)");
const timing = { duration: 230, easing: "cubic-bezier(.22,.7,.25,1)" };

function animateCards(cards, previous, animations) {
  if (motion.matches) return;
  let index = 0;
  for (const card of cards) {
    const before = previous.get(card);
    if (!before) {
      const frames = [{ opacity: 0, transform: "translateY(10px) scale(.98)" }, { opacity: 1, transform: "none" }];
      animations.set(card, card.animate(frames, { ...timing, fill: "backwards", delay: Math.min(index++, 6) * 24 }));
      continue;
    }
    const after = card.getBoundingClientRect();
    const x = before.left - after.left;
    const y = before.top - after.top;
    if (Math.abs(x) > .5 || Math.abs(y) > .5) {
      const frames = [{ transform: `translate(${x}px, ${y}px)` }, { transform: "none" }];
      animations.set(card, card.animate(frames, timing));
    }
  }
}

export function createCardList(list, { key, create, update }) {
  let records = new Map();
  const animations = new WeakMap();
  return function render(items, context) {
    const previous = new Map(Array.from(list.children, card => [card, card.getBoundingClientRect()]));
    for (const card of list.children) {
      animations.get(card)?.cancel();
      animations.delete(card);
    }

    const next = new Map();
    for (const item of items) {
      const id = key(item);
      if (next.has(id)) continue;
      const card = records.get(id) ?? create();
      update(card, item, context);
      next.set(id, card);
    }
    for (const [id, card] of records) if (!next.has(id)) card.remove();

    let cursor = list.firstElementChild;
    for (const card of next.values()) {
      if (card === cursor) cursor = cursor.nextElementSibling;
      else list.insertBefore(card, cursor);
    }
    records = next;
    animateCards(next.values(), previous, animations);
  };
}
