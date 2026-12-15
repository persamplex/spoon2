async ({url, key, steps}) => {
  const origin = new URL(url).origin;
  const control = 'button,[role=button],[role=combobox],[role=option],[role^=menuitem],[role=radio],[role=tab],[aria-haspopup],summary,select';
  const group = '[role=menu],[role=listbox],[role=radiogroup],[role=tablist],[popover],ul,[data-radix-menu-content]';
  const enabled = el => el.matches(control) && !el.closest(
    ':disabled,[disabled],[aria-disabled=true],[inert],[hidden],[data-disabled]:not([data-disabled=false]),.disabled,[aria-hidden=true]') &&
    !el.matches('button[type=submit],form button:not([type])') &&
    el.getClientRects().length && el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true}) &&
    getComputedStyle(el).pointerEvents !== 'none';
  const label = el => (el.getAttribute('aria-label') || el.innerText || el.title || '').trim().split('\n')[0].trim();
  const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
  const find = (css, text) => [...document.querySelectorAll(css)].filter(el =>
    enabled(el) && (!text || el.matches('select') || label(el) === text));
  function describe(el) {
    for (const attr of ['data-testid','data-value','aria-label','id']) {
      const value = el.getAttribute(attr);
      if (!value || value.length > 120 || /radix-|^:r/.test(value)) continue;
      const css = '[' + attr + '="' + CSS.escape(value) + '"]';
      if (find(css).length === 1) return [css];
    }
    const text = label(el);
    if (!text || text.length > 80) return null;
    const css = el.role ? '[role="' + CSS.escape(el.role) + '"]' : el.localName;
    return find(css, text).length === 1 ? [css, text] : null;
  }
  if (steps) {
    for (const [index, [css, text]] of steps.entries()) {
      const deadline = performance.now() + 1800;
      while (true) {
        if (location.origin !== origin) return {error:'wrong_tab'};
        let matches;
        try { matches = find(css, text); } catch { return {error:'invalid_selector'}; }
        if (matches.length === 1) {
          const el = matches[0];
          if (el instanceof HTMLSelectElement) {
            const options = [...el.options].filter(o => !o.matches(':disabled,[hidden]') && o.label === text);
            if (options.length !== 1) return {error:'option_missing'};
            el.selectedIndex = options[0].index;
            for (const name of ['input','change']) el.dispatchEvent(new Event(name, {bubbles:true}));
          } else if (el.getAttribute('aria-expanded') !== 'true' || index === steps.length - 1) {
            el.click();
          }
          break;
        }
        if (performance.now() > deadline) return {error:matches.length ? 'ambiguous_selector' : 'option_missing'};
        await wait(75);
      }
      await wait(125);
    }
    return {ok:true};
  }
  return new Promise(resolve => {
    const path = [], events = new AbortController();
    const timeout = setTimeout(() => finish({error:'menu_timeout'}), 45000);
    function finish(result) {
      events.abort();
      clearTimeout(timeout);
      delete globalThis[key];
      resolve(result);
    }
    globalThis[key] = () => finish({error:'cancelled'});
    const listen = {capture:true, signal:events.signal};
    document.addEventListener('change', event => {
      const el = event.target;
      if (!event.isTrusted || !(el instanceof HTMLSelectElement) || !enabled(el)) return;
      const ref = describe(el);
      if (!ref || ref.length !== 1) return finish({error:'ambiguous_selector'});
      const choices = [...el.options].filter(o => !o.matches(':disabled,[hidden]') && o.label)
        .slice(0,32).map(o => ({name:o.label, steps:[...path, [ref[0],o.label]]}));
      finish({choices});
    }, listen);
    document.addEventListener('click', event => {
      if (!event.isTrusted || location.origin !== origin) return;
      const el = event.target.closest(control);
      if (!el || !enabled(el) || el.matches('select')) return;
      const step = describe(el);
      if (!step || path.length >= 7) return finish({error:'ambiguous_selector'});
      const menu = el.closest(group);
      const opens = node => node.matches('[aria-haspopup]:not([aria-haspopup=false]),[aria-expanded],summary');
      if (opens(el) || (!menu && !el.matches('[role=option],[role^=menuitem],[role=radio],[role=tab]') && !path.length)) {
        path.push(step);
        return;
      }
      const choices = [];
      const peers = menu ? [...menu.querySelectorAll(control)] : [el];
      for (const node of [el, ...peers.filter(n => n !== el)]) {
        if (!enabled(node) || opens(node) || node.closest(group) !== menu || node.localName !== el.localName ||
            node.role !== el.role || !label(node) || label(node).length > 64) continue;
        const ref = describe(node);
        if (ref) choices.push({name:label(node), steps:[...path, ref]});
        if (choices.length === 32) break;
      }
      finish({choices});
    }, listen);
  });
}
