const reduced = matchMedia("(prefers-reduced-motion: reduce)");
const ease = "cubic-bezier(.2,.8,.2,1)";

export function createViewTransition(lifetime) {
  const running = new Set();

  function cancel() {
    for (const animation of running) animation.cancel();
    running.clear();
  }

  function play(el, frames, duration, delay = 0) {
    const animation = el.animate(frames, { duration, delay, easing: ease, fill: "backwards" });
    running.add(animation);
    return animation.finished.catch(() => {}).finally(() => running.delete(animation));
  }

  async function run(update, { outgoing, header, source, destination, incoming, direction = 0 }) {
    cancel();
    if (lifetime.aborted) return;
    if (reduced.matches || document.hidden || !outgoing?.animate) return update();

    const panel = header.closest(".page-panel");
    const before = panel.getBoundingClientRect();
    const origin = source?.getBoundingClientRect();
    // Commit the route synchronously so fast navigation cannot leave an older view mounted.
    update();
    const surface = incoming();
    if (!surface || surface.hidden) return;
    const after = panel.getBoundingClientRect();
    const target = destination?.();
    const end = target?.getBoundingClientRect();
    const dx = origin?.width && end?.width
      ? Math.max(-48, Math.min(48, (origin.x + origin.width / 2 - end.x - end.width / 2) * .16))
      : direction * 34;
    const jobs = [];
    if (Math.abs(before.height - after.height) > 2) {
      // Resize the panel outline without stretching the text inside.
      const shift = Math.min(64, Math.max(-64, before.top - after.top));
      const inset = Math.min(70, Math.max(0, (after.height - before.height) / 2));
      jobs.push(play(panel, [
        { transform: "translateY(" + shift + "px)", clipPath: "inset(" + inset + "px 0 round 24px)", opacity: .63 },
        { transform: "none", clipPath: "inset(0px 0 round 24px)", opacity: 1 }
      ], 295));
    }
    jobs.push(play(header, [
      { opacity: .2, transform: "translateX(" + direction * 16 + "px)" },
      { opacity: 1, transform: "none" }
    ], 225));
    jobs.push(play(surface, [
      { opacity: 0, transform: "translate(" + dx + "px, 9px) scale(.987)" },
      { opacity: 1, transform: "none" }
    ], 285));
    const cards = surface.querySelectorAll(":scope > a.card, .chat-tools, .composer, :scope > .site-settings-section, :scope > .card");
    [...cards].slice(0, 8).forEach((card, i) => {
      jobs.push(play(card, [
        { opacity: 0, transform: "translateY(14px) scale(.97)" },
        { opacity: 1, transform: "none" }
      ], 260, Math.min(i, 5) * 32));
    });
    if (target && target !== surface && end?.width) {
      jobs.push(play(target, [{ transform: "scale(.94)" }, { transform: "scale(1.015)", offset: .7 },
        { transform: "none" }], 320));
    }
    await Promise.all(jobs);
  }

  lifetime.addEventListener("abort", cancel, { once: true });
  return { run, cancel };
}
