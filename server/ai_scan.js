// Runs inside menu.js so discovery and replay use the same element references.
({kind, path, open, opens, documentId}, {origin, picker, control, group, enabled, label, describe, find, power, powerChoices, sliderChoices}) => {
  const identity = performance.timeOrigin;
  if (location.origin !== origin || (documentId && documentId !== identity)) return {error:'wrong_tab'};
  const candidates = [], nodes = [];
  const visible = el => el.getClientRects().length && el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})
    && !el.closest('[hidden],[inert],[aria-hidden=true]');
  const hints = /send|submit|composer|prompt|message|editor|input|chat|assistant|answer|markdown|response|prose|output|error|alert|warning|toast|limit|quota|model|gpt|reasoning|thinking|effort|power|instant|medium|high|low|deep|fast|standard|extended|auto|ارسال|پاسخ|مدل|تفکر|خطا/gi;
  const risky = /delete|remove|sign.?out|log.?out|purchase|subscribe|confirm|upgrade|حذف|خروج|خرید/i;
  const caption = el => [el.ariaLabel,el.title,el.dataset.testid,el.id,el.innerText?.slice(0,100)].join(' ');
  const responseBody = '[data-chatgpt-assistant-response] [data-response-body]';
  const effortButton = 'button[type=button][aria-haspopup=menu][data-composer-navigation-target=reasoning][data-selected-reasoning-effort]';
  function describeNode(el) {
    if (el.matches(responseBody)) return responseBody;
    if (el.matches('.ds-markdown')) return '.ds-markdown';
    for (const attr of ['data-testid','data-message-author-role','data-role','role','aria-label','id','type']) {
      const value = el.getAttribute(attr);
      if (!value || value.length > 80 || /radix-|^:r|^_r_/.test(value)) continue;
      const css = el.localName+'['+attr+'="'+CSS.escape(value)+'"]';
      if (document.querySelectorAll(css).length === 1 ||
          (attr.startsWith('data-') && value === 'assistant')) return css;
    }
    const parts = [];
    for (let node=el; node && node !== document.body && parts.length < 6; node=node.parentElement) {
      const cls = [...node.classList].filter(c=>/^[a-zA-Z][\w-]{2,45}$/.test(c)).slice(0,2);
      let part = node.localName + cls.map(c=>'.'+CSS.escape(c)).join('');
      parts.unshift(part);
      if (document.querySelectorAll(parts.join(' > ')).length === 1) return parts.join(' > ');
      parts[0] += ':nth-of-type(' + (1+[...node.parentElement.children].filter(n=>n.localName===node.localName).indexOf(node)) + ')';
    }
    return document.querySelectorAll(parts.join(' > ')).length === 1 ? parts.join(' > ') : null;
  }
  function add(el, type, local) {
    if (nodes.includes(el) || candidates.length >= 70) return;
    const tokens = [el.id,el.className,el.ariaLabel,el.title,el.dataset.testid,el.dataset.role,
      el.dataset.messageAuthorRole,el.dataset.composerNavigationTarget,
      el.matches(responseBody) ? 'assistant response' : '',
      el.matches('button,[role^=menuitem],[role=option]') ? el.innerText.slice(0,70) : ''].join(' ');
    const words = [...new Set(tokens.toLowerCase().match(hints) || [])].slice(0,8);
    const info = {id:nodes.length+1,type,tag:el.localName,role:el.role,words,
      composer:!!el.closest('form,[class*=composer],[data-testid*=composer]')};
    const menu = el.closest('[role=menu],[role=listbox]');
    const model = label(el).match(/^(?:GPT|Claude|Gemini|DeepSeek|Grok|Qwen|Llama)[- .]?[0-9.]+(?:[- ](?:mini|pro|flash|turbo|nano))?$/i);
    if (model) info.model = model[0];
    if (el.matches(picker)) info.opens = 'model list';
    if (kind === 'thinking' && type === 'open' && el.matches(effortButton) && el.ariaExpanded === 'false')
      info.opens = 'reasoning effort';
    if (kind === 'thinking' && el.matches(power) && menu?.id && local.choices?.length === 3) {
      // Only mark an explicit Power slider attached to its own unique composer button.
      const owner = find(effortButton).filter(b => b.ariaExpanded === 'true' && b.getAttribute('aria-controls') === menu.id);
      if (owner.length === 1 && local.choices.every(c => c.steps.length === 2 &&
          JSON.stringify(c.steps[0]) === JSON.stringify(describe(owner[0])))) {
        info.levels = local.choices.map(c => c.name);
      }
    }
    const detail = {inMenu:!!menu, popup:el.ariaHasPopup, selected:el.ariaChecked,
      optionCount:local.choices?.length, parentRole:el.parentElement?.role};
    nodes.push(el);
    candidates.push({info,detail,...local});
  }
  if (kind === 'chat' || kind === 'error') {
    const groups = kind === 'error' ?
      {error:'[role=alert],[aria-live=assertive],[class*=error i],[class*=warning i],[class*=toast i],[data-testid*=error i],[role=status]'} :
      {editor:'textarea,[contenteditable=true],[contenteditable=plaintext-only],input[type=text],[role=textbox]',
       answer:responseBody + ',[data-message-author-role=assistant],[data-author=assistant],[data-role=bot],[data-sender=bot],[data-author=model],[data-testid*=assistant i],[data-message-content],model-response,[data-role=assistant],[data-prose],[class*=markdown i],[class*=assistant i],[class*=response i],[class*=answer i],[class*=prose i],article',
       send:'button,[role=button],input[type=submit]'};
    for (const [type,css] of Object.entries(groups)) {
      if (type === 'answer') {
        const latest = [...document.querySelectorAll(responseBody + ',.ds-markdown')].filter(visible).at(-1);
        if (latest) {
          add(latest,type,{selector:describeNode(latest)});
          continue;
        }
      }
      let count = 0;
      for (const el of [...document.querySelectorAll(css)].reverse()) {
        if (!visible(el) || el.closest('nav,aside,[data-message-author-role=user]') || el.matches('input[type=password]')) continue;
        if (type === 'send' && (el.matches('[aria-haspopup],[aria-expanded]') || risky.test(caption(el)) ||
          !(/send|submit|ارسال/i.test(caption(el)) || el.matches('[type=submit]') ||
            (el.closest('form,[class*=composer]') && !label(el))))) continue;
        const selector = describeNode(el);
        if (selector && selector.length <= 500) add(el,type,{selector});
        if (++count >= 22) break;
      }
    }
  } else {
    for (const el of document.querySelectorAll(control)) {
      if (!enabled(el) || risky.test(caption(el)) || el.closest('nav,aside,article,a,[data-message-author-role]')) continue;
      const ref = describe(el);
      if (!ref) continue;
      const menu = el.closest(group);
      const expanded = el.ariaExpanded === 'true';
      if (kind === 'models' && el.matches(picker) && menu && find(picker).length === 1) {
        add(el,'open',{ref:[picker]});
        continue;
      }
      if (kind === 'models' && el.matches(power+',input[type=range]')) continue;
      if (kind === 'thinking' && el.matches('[role=menuitemradio]') && menu?.querySelector(picker)) continue;
      const opener = !el.matches('[data-model-picker-view-toggle]') && el.matches('button,[role=button],[role=menuitem],summary') &&
        el.matches('[aria-haspopup=menu],[aria-haspopup=listbox],[aria-haspopup=dialog],[aria-expanded],summary') &&
        !el.matches('[type=submit],[formaction],[popovertargetaction=hide]') &&
        /model|gpt|thinking|reasoning|effort|power|مدل|تفکر/i.test([label(el),el.dataset.testid,el.dataset.composerNavigationTarget].join(' '));
      if (opener && !expanded) {
        add(el,'open',{ref});
        continue;
      }
      let choices = [];
      if (el.matches(power)) choices = powerChoices(el,[...path]);
      else if (el.matches('input[type=range]')) choices = sliderChoices(el,[...path]);
      else if (el.matches('select') && ref.length === 1)
        choices = [...el.options].filter(o=>!o.matches(':disabled,[hidden]') && o.label)
          .slice(0,32).map(o=>({name:o.label,steps:[...path,[ref[0],o.label]]}));
      else if (!opener && !expanded && !el.matches('[data-model-picker-view-toggle],[aria-haspopup],[aria-expanded]') && (menu || el.matches('[role=option],[role^=menuitem],[role=radio],[role=tab]'))) {
        if (menu?.id) {
          const trigger = find('[aria-expanded=true]').filter(t=>t.getAttribute('aria-controls')===menu.id);
          if (trigger.length === 1 && (!path.length || path[0][0] === picker)) {
            const start = describe(trigger[0]);
            if (start) path = [start,...path];
          }
        }
        const route = [...path];
        // An already open picker still needs its intermediate step on a fresh page.
        if (kind === 'models' && el.matches('[role=menuitemradio]') && menu?.querySelector(picker)
            && !route.some(step=>step[0]===picker)) route.push([picker]);
        choices = [{name:label(el),steps:[...route,ref]}];
      }
      if (choices.length) add(el,el.matches(power+',input[type=range]')?'slider':'option',{choices});
    }
  }
  if (open) {
    const index = candidates.findIndex(c=>c.info.type==='open' && (!opens || c.info.opens === opens)
      && JSON.stringify(c.ref)===JSON.stringify(open));
    if (index < 0 || !enabled(nodes[index])) return {error:'ai_changed'};
    nodes[index].click();
    return {opened:true};
  }
  return {documentId:identity,candidates};
}
