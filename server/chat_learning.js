({url, key}) => new Promise(resolve => {
  const origin = new URL(url).origin;
  if (location.origin !== origin) return resolve({error: "wrong_tab"});

  const controls = 'button,[role=button],input[type=submit]';
  const editors = 'textarea,input:not([type]),input[type=text],input[type=search],[contenteditable]:not([contenteditable=false])';
  const assistant = [
    '[data-message-author-role=assistant]', '[data-role=assistant]', '[data-author=assistant]',
    '[data-role=bot]', '[data-sender=bot]', '[data-author=model]', '[data-testid*=assistant i]',
    '.assistant-answer', '.assistant-message', '.bot-message', '.message-assistant',
    'model-response', '[class*=assistantMessage i]', '[class*=botMessage i]'
  ].join(',');
  const body = '.markdown,.markdown-body,.prose,.ds-markdown,.markdown-main-panel,[data-message-content],[class*=markdown i]';
  const transcript = '[role=log],main,[role=main],[class*=conversation i],[class*=messages i]';
  const exclude = 'form,nav,aside,button,[role=button],[role=status],[role=alert],[role=dialog],pre,code,' +
    '[data-role=user],[data-message-author-role=user],[data-author=user],.user-message,[aria-hidden=true],[inert]';
  const visible = el => el instanceof HTMLElement && el.checkVisibility({checkVisibilityCSS:true, checkOpacity:true});
  const all = (css, root = document) => [...root.querySelectorAll(css)];
  const unique = (css, el) => {
    if (css.length > 500) return false;
    const matches = document.querySelectorAll(css);
    return matches.length === 1 && matches[0] === el;
  };

  function bases(el, reply = false) {
    const attrs = reply ? ['data-message-author-role','data-role','data-author','data-sender','data-testid']
      : ['data-testid','id','name','aria-label','role','type','contenteditable'];
    const candidates = [];
    for (const attr of attrs) {
      const value = el.getAttribute(attr);
      if (value && value.length < 90 && !/\d{4}|[a-f0-9]{10}|^:r|\s*\n/i.test(value)) {
        candidates.push(el.localName + '[' + attr + '=' + CSS.escape(value) + ']');
      }
    }
    for (const name of el.classList) {
      if (/^[a-z][a-z_-]{2,45}$/i.test(name) && !/active|disabled|loading|focus|hidden|streaming/i.test(name))
        candidates.push(el.localName + '.' + CSS.escape(name));
    }
    return [...candidates.slice(0, 8), el.localName];
  }

  function controlSelector(el) {
    const choices = bases(el);
    for (const css of choices) if (unique(css, el)) return css;
    for (let parent = el.parentElement, depth = 0; parent && depth < 5; depth++, parent = parent.parentElement) {
      for (const scope of bases(parent)) {
        if (!unique(scope, parent)) continue;
        for (const css of choices) {
          const scoped = scope + ' ' + css;
          if (unique(scoped, el)) return scoped;
        }
      }
    }
  }

  // Select the newest turn even when replies are nested in separate articles.
  function latest(el) {
    for (const base of bases(el, true)) {
      let css = ':nth-last-child(1 of ' + base + ')';
      let best = unique(css, el) ? css : null;
      let path = base;
      for (let p = el.parentElement, i = 0; p && i < 6 && !p.matches('body,main,[role=log]'); i++, p = p.parentElement) {
        const scope = p.localName + ':has(> ' + path + ')';
        const candidate = ':nth-last-child(1 of ' + scope + ') > ' + css;
        if (unique(candidate, el)) best = candidate;
        if (p.matches('article,[data-message-id],[data-turn-id]') || p.parentElement?.querySelectorAll(':scope > ' + scope).length > 1) break;
        path = p.localName + ' > ' + path;
        css = p.localName + ' > ' + css;
      }
      if (best) return best;
    }
  }

  let field, submitted = false, timer, baseline, sawUser = false;
  const selectors = {};
  const changed = new Map();
  function onInput(event) {
    if (!event.isTrusted || submitted || location.origin !== origin) return;
    const el = event.target.closest(editors);
    if (!el || el.closest('[inert]')) return;
    field = el;
    selectors['input-box'] = controlSelector(el);
  }

  const hint = el => ['aria-label','title','data-testid','id','class'].map(a => el.getAttribute(a)).join(' ') +
    ' ' + el.textContent.slice(0, 50);
  const isSend = el => el.matches('[type=submit]') || /send|submit|ارسال|发送|envoyer|enviar|senden|отправ/i.test(hint(el));
  const unrelated = el => /attach|upload|voice|microphone|settings|cancel|stop|emoji|delete|menu|copy/i.test(hint(el));
  function nearby() {
    for (let p = field.parentElement, i = 0; p && i < 5; i++, p = p.parentElement) {
      const options = all(controls, p).filter(el => visible(el) && !unrelated(el));
      const sends = options.filter(isSend);
      if (sends.length) return sends;
      if (p.matches('form,body,main') || options.length) return options;
    }
    return [];
  }

  function start(button) {
    if (button) selectors['send-button'] = controlSelector(button);
    if (submitted) return;
    submitted = true;
    baseline = new Set(all(assistant + ',' + body));
    observer.takeRecords();
  }
  function onClick(event) {
    if (!event.isTrusted || !field || submitted) return;
    const button = event.target.closest(controls);
    if (button && !unrelated(button) && (isSend(button) || nearby().includes(button))) start(button);
  }
  function onKey(event) {
    if (!event.isTrusted || submitted || !field?.contains(event.target) ||
        event.key !== 'Enter' || event.shiftKey || event.isComposing) return;
    const buttons = nearby();
    start(buttons.length === 1 ? buttons[0] : null);
  }
  function onSubmit(event) {
    if (event.isTrusted && event.target.contains(field) && event.submitter?.matches(controls)) start(event.submitter);
  }

  function consider(node) {
    const el = node.nodeType === 1 ? node : node.parentElement;
    if (!el?.isConnected) return;
    if (el.closest('[data-role=user],[data-message-author-role=user],[data-author=user],.user-message')) sawUser = true;
    if (el.closest(exclude) || el.closest(editors)) return;
    const role = el.closest(assistant);
    const content = el.closest(body);
    const log = el.closest(transcript);
    let target = content || role || (log && el.closest('article,[data-message-id],.message,.bubble,[role=listitem]'));
    if (!target && log?.matches('[role=log]') && el !== log) {
      target = el;
      while (target && target.parentElement !== log) target = target.parentElement;
    }
    if (!target || target.contains(field) || target.closest(exclude) || !visible(target)) return;
    const score = role ? (content ? 5 : 4) : content && log ? 3 : 1;
    const previous = changed.get(target);
    changed.set(target, {score, updates:(previous?.updates || 0) + 1});
  }

  function settle() {
    if (location.origin !== origin) return finish({error:'wrong_tab'});
    const candidates = [...changed].filter(([el, info]) =>
      el.isConnected && visible(el) && el.textContent.trim() &&
      (!baseline.has(el) || info.updates > 1) &&
      (info.score >= 4 || (info.score >= 3 && sawUser) || (info.updates > 1 && (info.score >= 3 || sawUser || changed.size > 1))));
    candidates.sort((a, b) => b[1].score - a[1].score);
    const top = candidates[0];
    if (!top) return;
    const peers = candidates.filter(([, info]) => info.score === top[1].score);
    if (peers.length > 1) return;
    const css = latest(top[0]);
    if (!css) return;
    selectors['answer-box'] = css;
    const button = selectors['send-button'] && document.querySelector(selectors['send-button']);
    if (selectors['send-button'] && (!visible(button) || unrelated(button))) {
      timer = setTimeout(settle, 350);
      return;
    }
    finish({selectors});
  }

  const observer = new MutationObserver(records => {
    if (!submitted) return;
    for (const record of records) {
      if (record.type === 'characterData') consider(record.target);
      for (const node of record.addedNodes) {
        consider(node);
        if (node.nodeType === 1) all(assistant + ',' + body + ',article,.message,.bubble,[role=listitem]', node).forEach(consider);
      }
    }
    if (changed.size && !timer) timer = setTimeout(() => { timer = null; settle(); }, 750);
  });
  const listeners = [['input', onInput], ['click', onClick], ['keydown', onKey], ['submit', onSubmit]];
  function finish(result) {
    clearTimeout(deadline);
    clearTimeout(timer);
    observer.disconnect();
    for (const [type, handler] of listeners) document.removeEventListener(type, handler, true);
    delete globalThis[key];
    resolve(result);
  }
  for (const [type, handler] of listeners) document.addEventListener(type, handler, true);
  observer.observe(document.documentElement, {subtree:true, childList:true, characterData:true});
  const deadline = setTimeout(() => finish({selectors}), 45000);
  globalThis[key] = () => finish({selectors:{}});
})
