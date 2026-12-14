const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");

export function createViewTransition(lifetime) {
  let active;
  let revision = 0;
  const html = document.documentElement;

  function cancel() {
    revision++;
    active?.skipTransition();
    active = undefined;
    html.classList.remove("spoon-view-motion");
  }

  async function run(update, fallback) {
    cancel();
    if (lifetime.aborted) return;
    if (reduceMotion.matches || document.hidden || !document.startViewTransition) {
      update();
      if (!reduceMotion.matches && !document.hidden) {
        fallback.animate([{ opacity: 0, transform: "translateY(4px)" }, { opacity: 1 }],
          { duration: 170, easing: "ease-out" });
      }
      return;
    }

    const current = revision;
    html.classList.add("spoon-view-motion");
    const transition = document.startViewTransition(() => {
      if (current === revision && !lifetime.aborted) update();
    });
    active = transition;
    void transition.ready.catch(() => {});
    try {
      await transition.finished;
    } finally {
      if (active === transition) cancel();
    }
  }

  lifetime.addEventListener("abort", cancel, { once: true });
  return { run, cancel };
}
