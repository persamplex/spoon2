({url, key, challenge}) => new Promise(resolve => {
  const origin = new URL(url).origin;
  if (location.origin !== origin) return resolve({error: "wrong_tab"});

  const controls = 'button,[role=button],input[type=submit],input[type=button],[data-testid*=send i],.ds-icon-button,[tabindex]:has(svg),div:has(> svg),span:has(> svg)';
  const editors = 'textarea,input:not([type]),input[type=text],input[type=search],[contenteditable]:not([contenteditable=false])';
  const responseBody = '[data-chatgpt-assistant-response] [data-response-body]';
  const assistant = [
    '[data-chatgpt-assistant-response]',
    '[data-message-author-role=assistant]', '[data-role=assistant]', '[data-author=assistant]',
    '[data-role=bot]', '[data-sender=bot]', '[data-author=model]', '[data-testid*=assistant i]',
    '.assistant-answer', '.assistant-message', '.bot-message', '.message-assistant',
    'model-response', '[class*=assistantMessage i]', '[class*=botMessage i]'
  ].join(',');
  const body = responseBody + ',.markdown,.markdown-body,.prose,.ds-markdown,.markdown-main-panel,[data-message-content],[class*=markdown i]';
  const transcript = '[role=log],main,[role=main],[class*=conversation i],[class*=messages i]';
  const exclude = 'form,nav,aside,button,[role=button],[role=status],[role=alert],[role=dialog],pre,code,' +
    '[data-role=user],[data-message-author-role=user],[data-author=user],.user-message,[aria-hidden=true],[inert]';
  const visible = el => el instanceof HTMLElement && !el.closest('[inert],[hidden],[aria-hidden=true]') && el.checkVisibility({checkVisibilityCSS:true, checkOpacity:true});
  const all = (css, root = document) => [...root.querySelectorAll(css)];
  const unique = (css, el) => {
    if (css.length > 500) return false;
    const matches = all(css).filter(visible);
    return matches.length === 1 && matches[0] === el;
  };

  function bases(el, reply = false) {
    const attrs = reply ? ['data-message-author-role','data-role','data-author','data-sender','data-testid']
      : ['data-testid','id','name','aria-label','title','role','type','contenteditable'];
    const candidates = [];
    for (const attr of attrs) {
      const value = el.getAttribute(attr);
      if (value && !(attr === "id" && /^(?:radix-|headlessui-)/i.test(value)) && value.length < 90 && !/\d{4}|[a-f0-9]{10}|^:r|\s*\n/i.test(value)) {
        candidates.push(el.localName + '[' + attr + '=' + CSS.escape(value) + ']');
      }
    }
    for (const name of el.classList) {
      if (/^[a-z][a-z_-]{2,45}$/i.test(name) && !/active|disabled|loading|focus|hidden|streaming/i.test(name))
        candidates.push(el.localName + '.' + CSS.escape(name));
    }
    return [...candidates.slice(0, 8), el.localName];
  }

  // Anchor anonymous controls to their composer, not the page's toolbar order.
  function anchored(el) {
    if (!field || field === el || !selectors['input-box']) return;
    let branch = selectors['input-box'];
    for (let p = field.parentElement, i = 0; p && i < 9 && !p.matches('body,html'); p = p.parentElement, i++) {
      const anchor = p.localName + ':has(> ' + branch + ')';
      if (p.contains(el) && unique(anchor, p)) {
        const choices = bases(el).filter(css => css !== el.localName);
        if (el.querySelector('svg')) choices.push(el.localName + ':has(svg)');
        for (const css of choices) if (unique(anchor + ' ' + css, el)) return anchor + ' ' + css;
        let path = '';
        for (let n = el; n !== p; n = n.parentElement) {
          const siblings = [...n.parentElement.children].filter(x => x.localName === n.localName);
          const index = siblings.length - siblings.indexOf(n);
          const tag = n.localName + (n === el && n.matches('[role=button]') ? '[role=button]' : '');
          path = ' > ' + tag + (siblings.length > 1 ? ':nth-last-of-type(' + index + ')' : '') + path;
        }
        if (unique(anchor + path, el)) return anchor + path;
      }
      branch = p.localName + ' > ' + branch;
    }
  }

  function controlSelector(el) {
    // The accessible name switches from the project name to "Ask ChatGPT".
    if (el === field && location.hostname === 'chats-ai.fastpass-panel.ir') {
      const editor = 'form [data-composer-input] .ProseMirror[contenteditable=true]';
      if (unique(editor, el)) return editor;
    }
    if (field && el !== field && location.hostname === 'gapgpt.ir') {
      const submit = '.composer-surface .composer-trailing button.submit-btn-v2';
      return unique(submit, el) && el.closest('.composer-surface') === field.closest('.composer-surface')
        ? submit : undefined;
    }
    const choices = bases(el);
    for (const css of choices) if (css !== el.localName && !css.includes("--primary") && unique(css, el)) return css;
    const scoped = anchored(el);
    if (scoped) return scoped;
    if (unique(el.localName, el)) return el.localName;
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
    const response = el.closest(responseBody);
    if (response && response === all(responseBody).filter(visible).at(-1)) return responseBody;
    const block = el.closest('.ds-markdown');
    if (block && block === all('.ds-markdown').at(-1)) return '.ds-markdown';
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
  const isSend = el => el.matches('[type=submit]') || /send(?!er)|submit|ارسال|发送|envoyer|enviar|senden|отправ|送信|보내기/i.test(hint(el));
  const unrelated = el => /attach|upload|voice|microphone|settings|cancel|stop|emoji|delete|menu|copy|search|record|dictat|audio|login|sign.?in|file-upload|پیوست|توقف|上传|语音|停止/i.test(hint(el));
  const disabled = el => el.matches(':disabled,[aria-disabled=true],[data-disabled=true],.ds-icon-button--disabled') ||
    getComputedStyle(el).pointerEvents === 'none' || /(?:^|[-_ ])disabled(?:$| )/i.test(el.className);
  const old = new Map();
  function nearby() {
    let options = [];
    for (let p = field.parentElement, i = 0; p && i < 9 && !p.matches('html'); i++, p = p.parentElement) {
      options = all(controls, p).filter(el => visible(el) && !unrelated(el) &&
        !el.contains(field) && !field.contains(el) && !el.closest('a,nav,aside,[inert]') &&
        !el.parentElement.closest('button,[role=button],.ds-icon-button'));
      if (options.some(isSend) || p.matches('form,main,[role=main]') ||
          (options.length && (p.clientHeight > 240 || i >= 5))) return options;
    }
    return options;
  }
  function rank() {
    const rect = field.getBoundingClientRect();
    const ranked = [];
    for (const el of nearby()) {
      if (disabled(el)) continue;
      const box = el.getBoundingClientRect();
      if (!box.width || !box.height || box.top > rect.bottom + 145 || box.bottom < rect.top - 65 ||
          box.left > rect.right + 140 || box.right < rect.left - 140) continue;
      const semantic = isSend(el);
      const enabled = old.get(el) === true;
      const appeared = !old.has(el) && el.querySelector('svg') && el.matches('button,[role=button],.ds-icon-button,[tabindex]');
      if (!semantic && !enabled && !appeared) continue;
      const edge = Math.abs(box.right - rect.right) < 100;
      const score = (semantic ? 12 : 0) + (enabled ? 8 : appeared ? 5 : 0) +
        (edge ? 2 : 0) + (el.querySelector('svg') ? 1 : 0);
      ranked.push({el, score});
    }
    ranked.sort((a,b) => b.score - a.score);
    return ranked.length && ranked[0].score >= 8 && (!ranked[1] || ranked[0].score - ranked[1].score >= 3)
      ? ranked[0].el : null;
  }

  function start(button) {
    if (button) selectors['send-button'] = controlSelector(button);
    if (submitted) return;
    submitted = true;
    baseline = new Set(all(assistant + ',' + body));
    observer.takeRecords();
    // Text may already be mounted when its parent becomes visible.
    if (challenge) timer = setTimeout(settle, 300);
  }
  function onClick(event) {
    if (!event.isTrusted || !field || submitted) return;
    const button = event.target.closest('button,[role=button],.ds-icon-button') || event.target.closest(controls);
    if (button && !unrelated(button) && (isSend(button) || nearby().includes(button))) start(button);
  }
  function onKey(event) {
    if (!event.isTrusted || submitted || !field?.contains(event.target) ||
        event.key !== 'Enter' || event.shiftKey || event.isComposing) return;
    const buttons = nearby();
    start(rank() || (buttons.length === 1 && isSend(buttons[0]) ? buttons[0] : null));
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
    const content = el.closest(responseBody) || el.closest('.ds-markdown,.markdown-body,.markdown-main-panel,[data-message-content],.markdown,.prose') || el.closest(body);
    const log = el.closest(transcript);
    let target = content || role || (log && el.closest('article,[data-message-id],.message,.bubble,[role=listitem]'));
    if (!target && log?.matches('[role=log]') && el !== log) {
      target = el;
      while (target && target.parentElement !== log) target = target.parentElement;
    }
    if (challenge && !target && el.matches('p,[dir=auto],[class*=reply i]') && el.textContent.trim() === challenge) target = el;
    if (!target || target.contains(field) || target.closest(exclude) || !visible(target)) return;
    const score = role ? (content ? 5 : 4) : content && log ? 3 : 1;
    const previous = changed.get(target);
    changed.set(target, {score, updates:(previous?.updates || 0) + 1});
  }

  function settle() {
    if (location.origin !== origin) return finish({error:'wrong_tab'});
    if (challenge) {
      const newest = all(responseBody).filter(visible).at(-1);
      if (newest && !baseline.has(newest)) consider(newest);
      const exact = [...changed.keys()].filter(el => el.isConnected && visible(el) &&
        !baseline.has(el) && el.innerText.trim() === challenge && !el.closest('[aria-busy=true],[data-streaming=true]'));
      for (const el of exact.reverse()) {
        const css = latest(el);
        if (css) return finish({selectors:{...selectors,'answer-box':css}});
      }
      timer = setTimeout(settle, 350);
      return;
    }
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
  if (!challenge) for (const [type, handler] of listeners) document.addEventListener(type, handler, true);
  observer.observe(document.documentElement, {subtree:true, childList:true, characterData:true});
  const deadline = setTimeout(() => finish({selectors}), 45000);
  globalThis[key] = () => finish({selectors:{}});
  if (challenge) globalThis[key].probe = phase => {
    if (location.origin !== origin || submitted) return null;
    if (phase === 'input') {
      const fields = all(editors).filter(el => visible(el) && !el.matches(':disabled,[readonly],[aria-disabled=true]') &&
        !el.closest('nav,aside,[inert],[role=search],form:has(input[type=password])') &&
        !/search|filter|email|password|جستجو/i.test([el.getAttribute('placeholder'),el.getAttribute('aria-label')].join(' ')) &&
        (el.matches('textarea') || el.isContentEditable || /chat|message|prompt|ask/i.test([el.id,el.getAttribute('placeholder'),el.getAttribute('aria-label')].join(' '))));
      if (fields.length !== 1) return null;
      field = fields[0];
      selectors['input-box'] = controlSelector(field);
      old.clear();
      for (const el of nearby()) old.set(el, disabled(el));
      return selectors['input-box'];
    }
    if (!field?.isConnected) return null;
    const button = rank();
    if (!button) return null;
    const selector = controlSelector(button);
    if (!selector) return null;
    start(button);
    return selector;
  };
})
