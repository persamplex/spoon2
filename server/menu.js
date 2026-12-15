async ({url, key, steps}) => {
  const origin = new URL(url).origin;
  const control = 'button,[role=button],[role=combobox],[role=option],[role^=menuitem],[role=radio],[role=tab],[aria-haspopup],summary,select,input[type=range]';
  const group = '[role=menu],[role=listbox],[role=radiogroup],[role=tablist],[popover],ul,[data-radix-menu-content]';
  const enabled = el => el.matches(control) && !el.closest(
    ':disabled,[disabled],[aria-disabled=true],[inert],[hidden],[data-disabled]:not([data-disabled=false]),.disabled,[aria-hidden=true]') &&
    !el.matches('button[type=submit],form button:not([type])') &&
    el.getClientRects().length && el.checkVisibility({checkOpacity:!el.matches("input[type=range]"), checkVisibilityCSS:true}) &&
    getComputedStyle(el).pointerEvents !== 'none';
  const label = el => (el.getAttribute('aria-label') || el.innerText || el.title || '').trim().split('\n')[0].trim();
  const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
  const find = (css, text) => [...document.querySelectorAll(css)].filter(el =>
    enabled(el) && (!text || el.matches('select,input[type=range]') || label(el) === text));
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
  function levels(el) {
    const min = Number(el.min || 0), max = Number(el.max || 100), step = Number(el.step || 1);
    const count = Math.floor((max - min) / step + 1e-8) + 1;
    if (!(step > 0 && count >= 2 && count <= 32)) return [el.value];
    return Array.from({length:count}, (_, i) => String(Number((min + step * i).toPrecision(12))));
  }
  function sliderChoices(el, path) {
    const ref = describe(el);
    if (!ref || ref.length !== 1) return [];
    const dialog = el.closest('[role=dialog]');
    if (!path.length && dialog?.ariaLabel) {
      const open = find('[aria-expanded=true]', dialog.ariaLabel);
      if (open.length === 1 && describe(open[0])) path.push(describe(open[0]));
    }
    const values = levels(el);
    const eco = location.hostname === 'ecogpt.com' && el.ariaLabel === 'Power' && values.join() === '0,1,2';
    return values.map(value => {
      const tick = [...(el.list?.options || [])].find(o => o.value === value);
      const current = value === el.value && el.getAttribute('aria-valuetext');
      const name = tick?.label || current || (eco && ['Instant','Medium','Thinking'][value]) || 'Level ' + value;
      return {name, steps:[...path, [ref[0],value]]};
    });
  }
  if (steps) {
    let resets = 0;
    // The closed project picker sometimes displays effort instead of the model.
    // Only skip the recorded model path when its exact name is already visible.
    if (location.origin === origin && location.hostname === 'chats-ai.fastpass-panel.ir' &&
        steps.length === 3 && steps[1][0] === '[data-model-picker-view-toggle="true"][role="menuitem"]' &&
        steps[2][0] === '[role="menuitemradio"]' && /^GPT-\d/.test(steps[2][1])) {
      const buttons = find('form button[aria-label="Select ChatGPT model"][aria-expanded=false]');
      if (buttons.length === 1 && buttons[0].innerText.trim() === steps[2][1] &&
          steps[0][0] === '[aria-label="Select\\ ChatGPT\\ model"]' && steps[0].length === 1)
        return {ok:true, modelAlreadySelected:true};
    }
    for (const [index, [css, text]] of steps.entries()) {
      const deadline = performance.now() + 3500;
      while (true) {
        if (location.origin !== origin) return {step:index+1,error:'wrong_tab'};
        let matches;
        try { matches = find(css, text); } catch { return {step:index+1,error:'invalid_selector'}; }
        if (matches.length === 1) {
          const el = matches[0];
          if (el.matches('input[type=range]')) {
            const target = Number(text);
            const fail = detail => ({step:index+1,error:'option_missing',detail,resets});
            if (!text?.trim() || !Number.isFinite(target)) return fail("range_invalid");
            const probe = el.cloneNode();
            probe.value = text;
            if (Number(probe.value) !== target || !probe.checkValidity()) return fail("range_invalid");
            // Controlled sliders may reset or remount while site preferences load.
            // Reapply only this absolute value, never the menu click or the send.
            if (Number(el.value) !== target) {
              Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el, text);
              for (const type of ['input','change']) el.dispatchEvent(new Event(type, {bubbles:true}));
            }
            await wait(250);
            const current = find(css,text);
            if (current.length !== 1 || !current[0].matches("input[type=range]") ||
                Number(current[0].value) !== target) {
              if (++resets >= 4 || performance.now() >= deadline) return fail("range_unstable");
              await wait(150);
              continue;
            }
            break;
          } else if (el instanceof HTMLSelectElement) {
            const options = [...el.options].filter(o => !o.matches(':disabled,[hidden]') && o.label === text);
            if (options.length !== 1) return {step:index+1,error:'option_missing'};
            el.selectedIndex = options[0].index;
            for (const name of ['input','change']) el.dispatchEvent(new Event(name, {bubbles:true}));
          } else if (el.getAttribute('aria-expanded') !== 'true' || index === steps.length - 1) {
            el.click();
          }
          break;
        }
        if (performance.now() > deadline) return {step:index+1,error:matches.length ? 'ambiguous_selector' : 'option_missing'};
        await wait(75);
      }
      await wait(125);
    }
    return resets ? {ok:true,resets} : {ok:true};
  }
  return new Promise(resolve => {
    const path = [], events = new AbortController();
    const timeout = setTimeout(() => finish({error:'menu_timeout'}), 45000);
    function finish(result) {
      events.abort();
      clearTimeout(timeout);
      clearTimeout(sliderTimer);
      delete globalThis[key];
      resolve(result);
    }
    globalThis[key] = () => finish({error:'cancelled'});
    const listen = {capture:true, signal:events.signal};
    let sliderTimer;
    function recordSlider(event) {
      const el = event.target;
      if (!event.isTrusted || !el.matches?.('input[type=range]') || !enabled(el) || location.origin !== origin) return;
      clearTimeout(sliderTimer);
      const choices = sliderChoices(el, path);
      sliderTimer = setTimeout(() => finish({choices}), event.type === 'input' ? 800 : 0);
    }
    for (const type of ['input','change','click']) document.addEventListener(type, recordSlider, listen);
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
      if (!el || !enabled(el) || el.matches('select,input[type=range]')) return;
      const step = describe(el);
      if (!step || path.length >= 7) return finish({error:'ambiguous_selector'});
      const menu = el.closest(group);
      const opens = node => node.matches('[aria-haspopup]:not([aria-haspopup=false]),[aria-expanded],summary');
      if (opens(el) || (!menu && !el.matches('[role=option],[role^=menuitem],[role=radio],[role=tab]') && !path.length)) {
        if (el.getAttribute('aria-expanded') === 'true') path.pop();
        else path.push(step);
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
