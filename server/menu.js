async ({url, key, steps, scan, prepareThinking}, inspect) => {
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
  const picker = '[data-model-picker-view-toggle="true"][role="menuitem"]';
  const power = '[data-reasoning-slider="true"][role="menuitem"]';
  const powerNames = ['Instant','Medium','High'];
  function powerValue(row) {
    const thumb = row?.querySelector('[role=slider][aria-valuemin="0"][aria-valuemax="2"]');
    const value = thumb?.getAttribute('aria-valuenow');
    return /^[012]$/.test(value) ? Number(value) : null;
  }
  const find = (css, text) => [...document.querySelectorAll(css)].filter(el =>
    enabled(el) && (!text || css === power || el.matches('select,input[type=range]') || label(el) === text));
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
  function powerChoices(row, path) {
    if (powerValue(row) === null || find(power).length !== 1) return [];
    // A user can start recording after opening the menu.
    if (!path.length) {
      const id = row.closest('[role=menu]')?.id;
      const triggers = find('[aria-expanded=true]').filter(el => id && el.getAttribute('aria-controls') === id);
      const ref = triggers.length === 1 && describe(triggers[0]);
      if (!ref) return [];
      path.push(ref);
    }
    return powerNames.map((name,i) => ({name, steps:[...path,[power,String(i)]]}));
  }
  // Fastpass keeps its Power row mounted but disabled behind the model list.
  // Escape returns to the composer without choosing a model. Only reopen the
  // unique button that owns this popup, and only after it reports closed.
  async function restorePower(expected) {
    if (location.origin !== origin || find(power).length) return;
    const menus = [...document.querySelectorAll('[role=menu][id]')].filter(menu =>
      menu.querySelector(picker) && menu.querySelector(power)?.closest('[aria-hidden=true],[hidden]') &&
      [...menu.querySelectorAll('[role=menuitemradio]')].some(enabled));
    if (menus.length !== 1) return;
    const menu = menus[0];
    const triggers = find('button[aria-haspopup=menu][aria-expanded=true]').filter(el =>
      el.getAttribute('aria-controls') === menu.id && (!expected || el === expected));
    if (triggers.length !== 1) return;
    const trigger = triggers[0];
    const option = [...menu.querySelectorAll('[role=menuitemradio]')].find(enabled);
    option.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',code:'Escape',bubbles:true,cancelable:true}));
    const deadline = performance.now() + 5000;
    while (trigger.ariaExpanded !== 'false' || (menu.isConnected && enabled(option))) {
      if (!trigger.isConnected || performance.now() >= deadline) return 'thinking_unavailable';
      await wait(50);
    }
    // The popup unmounts before its internal view resets to Power.
    await wait(350);
    if (location.origin !== origin || !trigger.isConnected || trigger.ariaExpanded !== 'false' ||
        !enabled(trigger) || performance.now() >= deadline) return 'thinking_unavailable';
    trigger.click();
    do {
      await wait(60);
      const rows = find(power);
      if (rows.length === 1 && powerValue(rows[0]) !== null &&
          rows[0].closest('[role=menu]')?.id === trigger.getAttribute('aria-controls')) return;
    } while (performance.now() < deadline);
    return 'thinking_unavailable';
  }
  async function setPower(text, deadline) {
    if (!/^[012]$/.test(text)) return false;
    const target = Number(text);
    // Re-read after each key. React may replace the thumb or the entire row.
    for (let move = 0; move <= 2; move++) {
      const rows = find(power);
      if (rows.length !== 1) return false;
      const row = rows[0], value = powerValue(row);
      if (value === null) return false;
      if (value === target) {
        await wait(250);
        const current = find(power);
        if (current.length !== 1 || powerValue(current[0]) !== target) return false;
        current[0].dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));
        return true;
      }
      if (move === 2 || performance.now() >= deadline) return false;
      const key = value < target ? 'ArrowRight' : 'ArrowLeft';
      row.focus({preventScroll:true});
      row.dispatchEvent(new KeyboardEvent('keydown',{key,code:key,bubbles:true,cancelable:true}));
      do {
        await wait(50);
        const next = find(power);
        if (next.length > 1) return false;
        const actual = powerValue(next[0]);
        if (actual !== null && actual !== value) {
          if (actual !== value + Math.sign(target - value)) return false;
          break;
        }
        if (performance.now() >= deadline) return false;
      } while (true);
    }
    return false;
  }
  if (prepareThinking || (scan?.kind === 'thinking' && !scan.open)) {
    if (location.origin !== origin || (scan?.documentId && scan.documentId !== performance.timeOrigin))
      return {error:'wrong_tab'};
    const error = await restorePower();
    if (error) return {error};
    if (prepareThinking) return {ok:true};
  }
  if (scan && inspect) return inspect(scan, {origin, picker, control, group, enabled, label, describe,
    find, power, powerChoices, sliderChoices});
  if (steps) {
    let resets = 0;
    for (const [index, [css, text]] of steps.entries()) {
      const deadline = performance.now() + 3500;
      while (true) {
        if (location.origin !== origin) return {step:index+1,error:'wrong_tab'};
        let matches;
        try { matches = find(css, text); } catch { return {step:index+1,error:'invalid_selector'}; }
        // Fastpass may already be showing the model list in an expanded menu.
        if (css === picker && !matches.length && index < steps.length - 1) {
          const [next, name] = steps[index+1];
          const options = find(next, name);
          if (options.length === 1 && options[0].matches('[role=menuitemradio]') &&
              options[0].closest('[role=menu]')?.querySelector(picker)) break;
        }
        if (matches.length === 1) {
          const el = matches[0];
          if (css === power) {
            if (!await setPower(text, deadline)) return {step:index+1,error:'option_missing',detail:'range_unstable'};
          } else if (el.matches('input[type=range]')) {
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
          } else if (el.ariaExpanded === 'true' && steps[index+1]?.[0] === power) {
            if (await restorePower(el)) return {step:index+1,error:'option_missing',detail:'range_unstable'};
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
    function recordPower(event) {
      if (!event.isTrusted || location.origin !== origin ||
          (event.type === 'keydown' && !['ArrowLeft','ArrowRight'].includes(event.key)) ||
          (event.type === 'pointerdown' && event.button !== 0)) return;
      const row = event.target.closest?.(power);
      if (row && enabled(row)) finish({choices:powerChoices(row,path)});
    }
    for (const type of ['pointerdown','keydown','click']) document.addEventListener(type,recordPower,listen);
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
        if (node.matches(power) || !enabled(node) || opens(node) || node.closest(group) !== menu || node.localName !== el.localName ||
            node.role !== el.role || !label(node) || label(node).length > 64) continue;
        const ref = describe(node);
        if (ref) choices.push({name:label(node), steps:[...path, ref]});
        if (choices.length === 32) break;
      }
      finish({choices});
    }, listen);
  });
}
