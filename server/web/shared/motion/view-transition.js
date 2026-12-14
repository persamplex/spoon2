const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");
const ease = "cubic-bezier(.22,.7,.25,1)";

function play(element, frames, duration, animations) {
  const animation = element.animate(frames, { duration, easing: ease, fill: "both" });
  animations.push(animation);
  return animation.finished.catch(() => {});
}

function box(element) {
  const rect = element?.getBoundingClientRect();
  return rect?.width && rect.height ? rect : null;
}

function fromBox(from, to) {
  const x = from.left - to.left;
  const y = from.top - to.top;
  return `translate(${x}px, ${y}px) scale(${from.width / to.width}, ${from.height / to.height})`;
}

export function createViewTransition(lifetime) {
  let active;

  function cancel() {
    const animations = active;
    active = undefined;
    animations?.forEach(animation => animation.cancel());
  }

  async function run(update, { outgoing, header, source, destination, incoming, direction = 0 }) {
    cancel();
    if (lifetime.aborted) return;
    if (reduceMotion.matches || document.hidden || !outgoing.animate) {
      update();
      return;
    }

    const animations = [];
    active = animations;
    const from = box(source);
    const moveOut = direction ? `translateX(${-direction * 20}px)` : "translateY(-8px)";
    const moveIn = direction ? `translateX(${direction * 26}px)` : "translateY(12px)";
    try {
      await Promise.all([outgoing, header].map(element => play(element, [
        { opacity: 1 }, { opacity: 0.12, transform: moveOut },
      ], 125, animations)));
      if (active !== animations) return;

      update();
      animations.splice(0).forEach(animation => animation.cancel());
      const target = destination?.();
      const to = box(target);
      const reveal = incoming();
      const entering = [
        play(header, [{ opacity: 0, transform: moveIn }, { opacity: 1, transform: "none" }], 220, animations),
        play(reveal, [{ opacity: 0.18, transform: from && to ? "none" : moveIn },
          { opacity: 1, transform: "none" }], 270, animations),
      ];
      if (from && to) entering.push(play(target, [
        { transformOrigin: "0 0", transform: fromBox(from, to) },
        { transformOrigin: "0 0", transform: "none" },
      ], 310, animations));
      await Promise.all(entering);
    } finally {
      if (active === animations) cancel();
    }
  }

  lifetime.addEventListener("abort", cancel, { once: true });
  return { run, cancel };
}
