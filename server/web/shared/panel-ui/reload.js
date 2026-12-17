// Use the panel's own toast for the final Settings save confirmation.
function settingsSavedToast(loadNotices = () => import("../components/notifications/notifications.js")) {
  const app = document.querySelector("#app-view");
  if (!app) return;
  let noticeCenter, dismiss;
  function connect() {
    const settings = app.querySelector("#settings");
    const status = settings?.querySelector(":scope > [role=status]");
    if (!status) return false;
    let fallback = false;
    const update = () => {
      if (fallback) { fallback = false; return; }
      if (settings.hidden || status.textContent.trim() !== "Saved") return;
      status.textContent = "";
      noticeCenter ??= loadNotices().then(module => module.createNotificationCenter());
      void noticeCenter.then(show => {
        if (!status.isConnected) return;
        dismiss?.();
        dismiss = show("Settings saved.","success",2800);
      }).catch(() => {
        noticeCenter = undefined;
        if (status.isConnected && !status.textContent) {
          fallback = true;
          status.textContent = "Saved";
        }
      });
    };
    new MutationObserver(update).observe(status,{childList:true,characterData:true,subtree:true});
    update();
    return true;
  }
  if (connect()) return;
  const mount = new MutationObserver(() => { if (connect()) mount.disconnect(); });
  mount.observe(app,{childList:true,subtree:true});
}
settingsSavedToast();

// Display-only CSS token colors for the three selector inputs.
function selectorTokens(source) {
  const pattern = /(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|::?[\w-]+|[.#][\w-]+|\\.|\b\d+(?:\.\d+)?\b|[\w-]+|[^]/g;
  return Array.from(source.matchAll(pattern),([text],i) => {
    const lead=text[0];
    const kind = lead === '"' || lead === "'" || lead === "\\" ? "value"
      : lead === ":" ? "pseudo" : lead === "." || lead === "#" ? "class"
      : /^[0-9]/.test(lead) ? "number"
      : /^[a-z_-]/i.test(lead) ? "word"
      : /[\[\]()>+=~*|^$]/.test(lead) ? "symbol" : "";
    return {text,kind};
  });
}
function highlightSelectorFields() {
  const app = document.querySelector("#app-view");
  if (!app) return;
  const selector=".action-selector > input:is(#action-input,#action-send,#action-answer)";
  function mount() {
    const dialog = app.querySelector("#site-action-editor");
    if (!dialog) return false;
    const entries = Array.from(dialog.querySelectorAll(selector),input => {
      const row=input.parentElement, overlay=document.createElement("span");
      overlay.className="selector-color-overlay";
      overlay.setAttribute("aria-hidden","true");
      row.append(overlay);
      return {input,row,overlay,last:null};
    });
    function update() {
      if(!dialog.open) return;
      for(const entry of entries) {
        const {input,row,overlay}=entry;
        const value=input.value;
        if(value===entry.last) continue;
        entry.last=value;
        row.classList.toggle("selector-colored",Boolean(value));
        overlay.replaceChildren(...selectorTokens(value).map(({text,kind}) => {
          const token=document.createElement("span");
          if(kind) token.className="selector-token-"+kind;
          token.textContent=text;
          return token;
        }));
      }
    }
    let timer;
    function openChanged() {
      clearInterval(timer);
      if(dialog.open) { update(); timer=setInterval(update,180); }
    }
    for(const {input} of entries) input.addEventListener("input",update);
    new MutationObserver(openChanged).observe(dialog,{attributes:true,attributeFilter:["open"]});
    dialog.addEventListener("close",()=>clearInterval(timer));
    openChanged();
    return true;
  }
  if(mount()) return;
  const observer = new MutationObserver(() => { if(mount()) observer.disconnect(); });
  observer.observe(app,{childList:true,subtree:true});
}
highlightSelectorFields();

// Move the existing website action into the grid without replacing its handler.
function tileWebsiteAddAction() {
  const app = document.querySelector("#app-view");
  if (!app) return;
  const place = () => {
    const details = app.querySelector("#device-detail");
    const add = details?.querySelector(".website-heading .site-add");
    const grid = details?.querySelector(".device-boxes");
    if (!add || !grid) return;
    const tile = document.createElement("li");
    tile.className = "website-add-tile";
    add.setAttribute("aria-label","Add website");
    add.title = "Add website";
    tile.append(add);
    grid.append(tile);
  };
  place();
  new MutationObserver(place).observe(app,{childList:true,subtree:true});
}
tileWebsiteAddAction();

// Prefer verified, first-party site icons in the Websites grid.
function polishWebsiteTiles() {
  const app = document.querySelector("#app-view");
  if (!app) return;
  const branded = new Set(["ecogpt.com","deepai.org","lumo.proton.me","duck.ai","chatgpt.com","build.nvidia.com"]);
  const bitmaps = new Map();
  let iconModule;
  function bitmap(host) {
    if (!bitmaps.has(host)) {
      iconModule ??= import("./website-icons.js");
      bitmaps.set(host,iconModule.then(({websiteIconBytes}) => {
        const bytes = Uint8Array.from(atob(websiteIconBytes[host]),c => c.charCodeAt(0));
        return createImageBitmap(new Blob([bytes],{type:"image/png"}));
      }).catch(() => null));
    }
    return bitmaps.get(host);
  }
  const selector = ".device-boxes button.site-tile";
  const tiles = new WeakSet();
  function polish(tile) {
    if (tiles.has(tile)) return;
    let url;
    try { url = new URL(tile.title); } catch { return; }
    const host = url.hostname.toLowerCase();
    const label = tile.querySelector(".website-caption small");
    const badge = tile.querySelector(".website-icon");
    if (!label || !badge) return;
    tiles.add(tile);
    if (host === "build.nvidia.com") {
      const match = url.pathname.match(/\b(nemotron|qwen)\b/i);
      if (match) {
        const name = "NVIDIA · " + (match[1].toLowerCase() === "qwen" ? "Qwen" : "Nemotron");
        label.textContent = name;
        tile.setAttribute("aria-label","Settings for " + name);
      }
    }
    if (!branded.has(host)) return;
    tile.dataset.siteBrand = host;
    void bitmap(host).then(image => {
      if (!image || !tile.isConnected || !tile.contains(badge)) return;
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = 64;
      canvas.setAttribute("aria-hidden","true");
      const context = canvas.getContext("2d");
      if (!context) return;
      const ratio = Math.min(64/image.width,64/image.height);
      const w=image.width*ratio,h=image.height*ratio;
      context.drawImage(image,(64-w)/2,(64-h)/2,w,h);
      badge.replaceChildren(canvas);
    });
  }
  app.querySelectorAll(selector).forEach(polish);
  new MutationObserver(records => {
    for(const record of records) for(const node of record.addedNodes) {
      if (node.nodeType !== 1) continue;
      if (node.matches(selector)) polish(node);
      for(const tile of node.querySelectorAll(selector)) polish(tile);
    }
  }).observe(app,{subtree:true,childList:true});
}
polishWebsiteTiles();

// Stable glitter particles react locally to nearby mouse movement.
function mountBackgroundGlitter() {
  const root = document.documentElement;
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  canvas.className = "spoon-background-glitter";
  canvas.setAttribute("aria-hidden","true");
  document.body.prepend(canvas);
  root.dataset.spoonGlitter = "ready";
  const fine = matchMedia("(any-hover: hover) and (any-pointer: fine)");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  let width = 0, height = 0, dots = [], frame = null, pointer = null, ink, accent, light = false;
  function readPalette() {
    const style = getComputedStyle(root);
    light = root.dataset.spoonTheme === "light" ||
      (root.dataset.spoonTheme === "custom" && root.dataset.spoonCustomScheme === "light");
    ink = root.dataset.spoonTheme === "custom"
      ? style.getPropertyValue("--custom-background-ink").trim() || "#ecf9ff"
      : root.dataset.spoonTheme === "light" ? "#244b68" : "#ecf9ff";
    accent = style.getPropertyValue("--accent").trim() || ink;
    queue();
  }
  function resize() {
    width = root.clientWidth;
    height = root.clientHeight;
    if (!width || !height) return;
    const dpr = Math.min(1.75,window.devicePixelRatio || 1);
    canvas.width = Math.round(width*dpr);
    canvas.height = Math.round(height*dpr);
    ctx.setTransform(dpr,0,0,dpr,0,0);
    let seed = 19871;
    const rand = () => { seed = (Math.imul(seed,1664525)+1013904223)>>>0; return seed/4294967296; };
    const count = Math.min(860,Math.max(55,Math.round(width*height/1320)));
    const columns = Math.max(1,Math.round(Math.sqrt(count*width/height)));
    const rows = Math.ceil(count/columns);
    dots = Array.from({length:count},(_,i) => ({
      x:(i%columns+.1+.8*rand())*width/columns,
      y:(Math.floor(i/columns)+.1+.8*rand())*height/rows,
      size:.55+rand()*1.25, base:.11+rand()*.22, shiftX:0,shiftY:0,spark:0,
      tint:rand()>.42, diamond:rand()>.76
    }));
    queue();
  }
  function queue() {
    if (frame === null && !document.hidden) frame=requestAnimationFrame(draw);
  }
  function draw() {
    frame = null;
    if (document.hidden) return;
    ctx.clearRect(0,0,width,height);
    let settling = false;
    for(const dot of dots) {
      let shiftX=0,shiftY=0,spark=0;
      if(pointer && !reduced.matches) {
        const dx=dot.x-pointer.x,dy=dot.y-pointer.y,d=Math.hypot(dx,dy);
        if(d>0 && d<105) {
          spark=(1-d/105)**1.55;
          shiftX=dx/d*13*spark;
          shiftY=dy/d*13*spark;
        }
      }
      const rate=reduced.matches?1:.22;
      dot.shiftX+=(shiftX-dot.shiftX)*rate;
      dot.shiftY+=(shiftY-dot.shiftY)*rate;
      dot.spark+=(spark-dot.spark)*rate;
      if(Math.abs(shiftX-dot.shiftX)+Math.abs(shiftY-dot.shiftY)+Math.abs(spark-dot.spark)>.025) settling=true;
      const x=dot.x+dot.shiftX,y=dot.y+dot.shiftY,r=dot.size*((light?1:.76)+dot.spark*.69);
      ctx.globalAlpha=Math.min(.92,dot.base*(light?1.65:1)+dot.spark*.62);
      ctx.fillStyle=dot.spark>.32||dot.tint?accent:ink;
      if(dot.diamond||dot.spark>.55) {
        ctx.beginPath();
        ctx.moveTo(x,y-r*1.6);ctx.lineTo(x+r,y);ctx.lineTo(x,y+r*1.6);ctx.lineTo(x-r,y);
        ctx.closePath();ctx.fill();
      } else {
        ctx.fillRect(x-r*.5,y-r*.5,r,r);
      }
    }
    ctx.globalAlpha=1;
    if(settling) queue();
  }
  function clearPointer() { pointer=null;queue(); }
  window.addEventListener("pointermove",e => {
    if (e.pointerType!=="mouse" || !fine.matches || reduced.matches || document.hidden) return;
    pointer={x:e.clientX,y:e.clientY};queue();
  },{passive:true});
  window.addEventListener("pointerout",e => { if (!e.relatedTarget) clearPointer(); },{passive:true});
  window.addEventListener("blur",clearPointer);
  window.addEventListener("resize",resize,{passive:true});
  document.addEventListener("visibilitychange",() => {
    if(document.hidden && frame!==null) {cancelAnimationFrame(frame);frame=null;}
    clearPointer();
  });
  fine.addEventListener("change",clearPointer);
  reduced.addEventListener("change",clearPointer);
  new MutationObserver(readPalette).observe(root,{attributes:true,attributeFilter:["data-spoon-theme","style"]});
  readPalette();
  resize();
}
mountBackgroundGlitter();

// UI-only password visibility and particle reassembly on successful sign-in.
function signInEffects() {
  const app = document.querySelector("#app-view");
  if (!app) return;
  let before;
  app.addEventListener("submit",event => {
    const form = event.target;
    if (form.id !== "unlock" || form.hidden) return;
    const panel = form.closest(".page-panel");
    if (panel) {
      const style = getComputedStyle(panel);
      before = {panel,rect:panel.getBoundingClientRect(),surface:style.backgroundColor,
        accent:style.getPropertyValue("--accent").trim() || "#8ce7dd"};
    }
  },true);
  function watch() {
    const form = app.querySelector("#unlock");
    const input = form?.querySelector("#key");
    if (!input) return false;
    const wrap = document.createElement("div");
    wrap.className = "signin-password-wrap";
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "signin-password-toggle";
    toggle.setAttribute("aria-controls",input.id);
    input.before(wrap);
    wrap.append(input,toggle);
    const reveal = on => {
      input.type = on ? "text" : "password";
      toggle.textContent = on ? "Hide" : "Show";
      toggle.setAttribute("aria-label",on ? "Hide password" : "Show password");
    };
    reveal(false);
    toggle.addEventListener("click",() => reveal(input.type === "password"));
    form.addEventListener("submit",() => reveal(false),true);
    new MutationObserver(() => {
      if (!form.hidden) {
        reveal(false);
        return;
      }
      if (!before) return;
      const origin = before;
      before = undefined;
      if (document.hidden || matchMedia("(prefers-reduced-motion: reduce)").matches ||
          typeof origin.panel.animate !== "function" || !origin.panel.isConnected) return;
      scatterSignIn(origin);
    }).observe(form,{attributes:true,attributeFilter:["hidden"]});
    return true;
  }
  if (watch()) return;
  const mount = new MutationObserver(() => { if (watch()) mount.disconnect(); });
  mount.observe(app,{childList:true,subtree:true});
}

function scatterSignIn({panel,rect,surface,accent}) {
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d");
  if (!ctx || !rect.width || !rect.height) return;
  canvas.className = "signin-dust";
  canvas.setAttribute("aria-hidden","true");
  const width = document.documentElement.clientWidth, height = document.documentElement.clientHeight;
  const dpr = Math.min(2,window.devicePixelRatio || 1);
  canvas.width = width*dpr;
  canvas.height = height*dpr;
  ctx.scale(dpr,dpr);
  document.body.append(canvas);
  const duration = 1080;
  let frame, ending = false, target = panel.getBoundingClientRect();
  const surfaceIn = panel.animate([
    {opacity:0,offset:0},
    {opacity:0,offset:.46},
    {opacity:.72,offset:.82},
    {opacity:1,offset:1}
  ],{duration,easing:"linear"});
  const particles = Array.from({length:190},(_,i) => {
    const u = Math.random(), v = Math.random(), baseAngle = Math.atan2(v-.5,u-.5);
    const edge = i%3===0;
    const endU = edge && i%4<2 ? (i%2) : Math.random();
    const endV = edge && i%4>=2 ? (i%2) : Math.random();
    const speed = 80+Math.random()*180, angle = baseAngle+(Math.random()-.5)*1.8;
    return {x:rect.left+rect.width*u,y:rect.top+rect.height*v,dx:Math.cos(angle)*speed,
      dy:Math.sin(angle)*speed,endU,endV,size:1.2+Math.random()*3,accent:i%4!==0};
  });
  const clean = () => {
    if (ending) return;
    ending = true;
    cancelAnimationFrame(frame);
    surfaceIn.cancel();
    canvas.remove();
    window.removeEventListener("resize",clean);
    window.removeEventListener("hashchange",clean);
  };
  window.addEventListener("resize",clean,{once:true});
  window.addEventListener("hashchange",clean,{once:true});
  let start, sampled = false;
  const tick = now => {
    if (ending || !panel.isConnected || document.hidden) { clean(); return; }
    start ??= now;
    const t = Math.min(1,(now-start)/duration);
    if (!sampled && t >= .38) { target = panel.getBoundingClientRect(); sampled = true; }
    ctx.clearRect(0,0,width,height);
    if(t < .2) {
      ctx.globalAlpha=Math.max(0,1-t/.2)*.82;
      ctx.fillStyle=surface;
      ctx.beginPath();
      ctx.roundRect(rect.left,rect.top,rect.width,rect.height,26);
      ctx.fill();
    }
    const burst = Math.min(1,t/.38), gather = Math.max(0,(t-.38)/.62);
    const push = 1-(1-burst)**2, pull = gather*gather*(3-2*gather);
    for(const p of particles) {
      const x=p.x+p.dx*push, y=p.y+p.dy*push;
      const tx=target.left+target.width*p.endU, ty=target.top+target.height*p.endV;
      const px=x+(tx-x)*pull, py=y+(ty-y)*pull;
      const size=p.size*(1-.66*gather);
      ctx.globalAlpha=(.28+.65*burst)*(1-gather**2);
      ctx.fillStyle=p.accent ? accent : surface;
      ctx.fillRect(px-size/2,py-size/2,size,size);
    }
    if(t>=1) clean();
    else frame=requestAnimationFrame(tick);
  };
  frame=requestAnimationFrame(tick);
}
signInEffects();

// Keep raw browser header errors out of the sign-in layout.
function manageSignInNotices(loadNotices = () => import("../components/notifications/notifications.js")) {
  const panel = document.querySelector("#app-view");
  if (!panel) return;
  let noticeCenter, dismiss;
  const clean = () => {
    const form = panel.querySelector("#unlock");
    const status = panel.querySelector("#status");
    if (!form || form.hidden || !status) return;
    const raw = status.textContent.trim();
    if (/^Panel session expired\. Sign in again\.(?: Trace [a-f0-9]+)?$/i.test(raw)) {
      status.textContent = "";
      return;
    }
    const incorrect = /^Incorrect panel password\.$/i.test(raw);
    const keyboard = /headers|requestinit/i.test(raw) && /ISO-8859-1|ByteString/i.test(raw);
    if (!incorrect && !keyboard) return;
    const message = incorrect ? "Incorrect password. Try again."
      : "Switch to the English keyboard and enter the panel password again.";
    status.textContent = "";
    noticeCenter ??= loadNotices().then(module => module.createNotificationCenter());
    void noticeCenter.then(show => {
      if (form.hidden || !status.isConnected) return;
      dismiss?.();
      dismiss = show(message,incorrect ? "error" : "warning",6500);
    }).catch(() => {
      noticeCenter = undefined;
      if (!form.hidden && status.isConnected && !status.textContent) status.textContent = message;
    });
  };
  const connect = () => {
    const status = panel.querySelector("#status");
    if (!status) return false;
    clean();
    new MutationObserver(clean).observe(status,{childList:true,characterData:true,subtree:true});
    return true;
  };
  if (connect()) return;
  const mount = new MutationObserver(() => { if (connect()) mount.disconnect(); });
  mount.observe(panel,{childList:true,subtree:true});
}
manageSignInNotices();

// Rename the existing sign-out action without changing its icon or handler.
function renameLogout() {
  const panel = document.querySelector("#app-view");
  if (!panel) return;
  const rename = () => {
    const button = panel.querySelector("button#lock");
    const label = [...(button?.childNodes ?? [])].find(node =>
      node.nodeType === 3 && node.textContent.trim() === "Lock panel");
    if (label) {
      label.textContent = "Logout";
      return true;
    }
    return button?.textContent.trim() === "Logout";
  };
  if (rename()) return;
  const observer = new MutationObserver(() => {
    if (rename()) observer.disconnect();
  });
  observer.observe(panel,{childList:true,subtree:true});
}
renameLogout();

const clampColor = n => Math.min(1, Math.max(0, n));
function hsvFromHex(hex, previousHue = 0) {
  const [r,g,b] = [1,3,5].map(i => parseInt(hex.slice(i,i+2),16) / 255);
  const max = Math.max(r,g,b), d = max - Math.min(r,g,b);
  const h = !d ? previousHue : ((max === r ? (g-b)/d : max === g ? 2+(b-r)/d : 4+(r-g)/d)*60+360)%360;
  return {h,s:max ? d/max : 0,v:max};
}
function hueRgb(h) {
  const x = 1 - Math.abs(h / 60 % 2 - 1);
  return [[1,x,0],[x,1,0],[0,1,x],[0,x,1],[x,0,1],[1,0,x]][Math.floor(h / 60)%6];
}
function hexFromHsv(h,s,v) {
  return "#" + hueRgb(h).map(c => Math.round(255*v*(1-s+s*c)).toString(16).padStart(2,"0")).join("");
}
function squareToDisc(x,y) {
  const d = Math.hypot(x,y);
  const scale = d ? Math.max(Math.abs(x),Math.abs(y))/d : 1;
  return [x*scale,y*scale];
}
function discToSquare(x,y) {
  const m = Math.max(Math.abs(x),Math.abs(y)), d = Math.hypot(x,y);
  const scale = m ? Math.min(1,d)/m : 1;
  return [x*scale,y*scale];
}

const defaultSeed = "#87e6d5";
function paletteFromSeed(seed) {
  const light = luminance(seed) > .72;
  const mix = (neutral, fraction) => "#" + [1,3,5].map(i => {
    const component = parseInt(seed.slice(i,i+2),16);
    return Math.round(neutral*(1-fraction)+component*fraction).toString(16).padStart(2,"0");
  }).join("");
  return {
    background: light ? mix(232,.37) : mix(8,.20),
    surface: light ? mix(249,.18) : mix(25,.28),
    accent: seed
  };
}
const validHex = value => typeof value === "string" && /^#[0-9a-f]{6}$/i.test(value);
const luminance = hex => [1,3,5].map(i => parseInt(hex.slice(i,i+2),16) / 255)
  .map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4)
  .reduce((sum,v,i) => sum + v * [.2126,.7152,.0722][i], 0);
const foreground = hex => luminance(hex) > .179 ? "#000000" : "#ffffff";

function mountPanelTheme() {
  const masthead = document.querySelector(".masthead");
  if (!masthead || masthead.querySelector(".theme-picker")) return;
  const key = "spoon2-home-theme", colorKey = key + "-colors";
  const modes = new Map([["dark","Dark"],["light","Light"],["system","System"],["custom","Custom"]]);
  const system = matchMedia("(prefers-color-scheme: light)");
  let saved, seed = defaultSeed;
  try {
    saved = localStorage.getItem(key);
    const stored = JSON.parse(localStorage.getItem(colorKey));
    if (validHex(stored)) seed = stored;
    else if (validHex(stored?.accent)) seed = stored.accent;
  } catch { /* Storage is optional. */ }
  const root = document.documentElement;
  const make = (tag, text) => {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    return node;
  };
  const button = (text, cls) => {
    const node = make("button", text);
    node.type = "button";
    node.className = cls;
    return node;
  };
  const label = make("div");
  label.className = "theme-picker";
  const caption = make("span","Theme");
  const trigger = button("","theme-menu-trigger");
  const triggerText = make("span");
  trigger.append(triggerText);
  trigger.setAttribute("aria-haspopup","menu");
  trigger.setAttribute("aria-expanded","false");
  trigger.setAttribute("aria-controls","spoon2-theme-menu");
  const menu = make("div");
  menu.className = "theme-menu";
  menu.id = "spoon2-theme-menu";
  menu.hidden = true;
  menu.setAttribute("role","menu");
  menu.setAttribute("aria-label","Theme");
  const entries = new Map();
  let selected = modes.has(saved) ? saved : "dark";
  function hideMenu(focus = false) {
    menu.hidden = true;
    trigger.setAttribute("aria-expanded","false");
    if (focus) trigger.focus();
  }
  function showMenu() {
    menu.hidden = false;
    trigger.setAttribute("aria-expanded","true");
    entries.get(selected).focus();
  }
  for(const [value,name] of modes) {
    const item = button(name,"theme-menu-item");
    item.setAttribute("role","menuitemradio");
    item.tabIndex = -1;
    item.addEventListener("click",() => {
      selected = value;
      hideMenu(true);
      apply();
      try { localStorage.setItem(key,selected); } catch {}
      if (value === "custom") openWheel();
    });
    entries.set(value,item);
    menu.append(item);
  }
  trigger.addEventListener("click",() => menu.hidden ? showMenu() : hideMenu());
  trigger.addEventListener("keydown",event => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      showMenu();
    }
  });
  menu.addEventListener("keydown",event => {
    if (event.key === "Escape") { event.preventDefault(); hideMenu(true); return; }
    const items = [...entries.values()], index = items.indexOf(document.activeElement);
    const next = {ArrowDown:(index+1)%items.length,ArrowUp:(index+items.length-1)%items.length,Home:0,End:items.length-1}[event.key];
    if (next !== undefined) { event.preventDefault(); items[next].focus(); }
  });
  label.addEventListener("focusout",event => { if (!label.contains(event.relatedTarget)) hideMenu(); });
  document.addEventListener("pointerdown",event => { if (!label.contains(event.target)) hideMenu(); });
  addEventListener("hashchange",() => hideMenu());
  label.append(caption,trigger,menu);
  const dialog = make("dialog");
  dialog.className = "theme-colors-dialog";
  dialog.setAttribute("aria-labelledby","theme-colors-title");
  const title = make("h2","Custom theme");
  title.id = "theme-colors-title";
  dialog.append(title);
  const guide = make("p","Choose one color to update the entire panel.");
  guide.className = "theme-seed-guide";
  dialog.append(guide);
  let hsv = hsvFromHex(seed), previous = seed, drawnHue;
  const stage = make("div");
  stage.className = "theme-wheel";
  const ring = make("div");
  ring.className = "theme-wheel-ring";
  ring.tabIndex = 0;
  ring.setAttribute("role","slider");
  ring.setAttribute("aria-label","Hue");
  ring.setAttribute("aria-valuemin","0");
  ring.setAttribute("aria-valuemax","359");
  const ringMark = make("span");
  ringMark.className = "theme-wheel-marker";
  ring.append(ringMark);
  const disc = button("","theme-wheel-disc");
  const canvas = make("canvas");
  canvas.width = canvas.height = 144;
  canvas.setAttribute("aria-hidden","true");
  const discMark = make("span");
  discMark.className = "theme-wheel-marker";
  disc.append(canvas,discMark);
  stage.append(ring,disc);
  dialog.append(stage);

  const readout = make("div");
  readout.className = "theme-wheel-readout";
  const swatch = make("span");
  swatch.className = "theme-wheel-swatch";
  swatch.setAttribute("aria-hidden","true");
  const restore = button("","theme-wheel-previous");
  restore.setAttribute("aria-label","Restore previous color");
  restore.title = "Restore previous color";
  restore.addEventListener("click",() => choose(previous));
  const hex = make("input");
  hex.type = "text";
  hex.maxLength = 7;
  hex.spellcheck = false;
  hex.setAttribute("aria-label","Hex color");
  hex.pattern = "#[0-9a-fA-F]{6}";
  hex.addEventListener("input",() => { if(validHex(hex.value)) choose(hex.value); });
  hex.addEventListener("blur",() => { hex.value = seed; });
  readout.append(swatch,restore,hex);
  if ("EyeDropper" in window) {
    const drop = button("Pick","theme-wheel-dropper");
    drop.title = "Pick a color from the screen";
    drop.addEventListener("click",async () => {
      try { choose((await new EyeDropper().open()).sRGBHex); } catch {}
    });
    readout.append(drop);
  }
  dialog.append(readout);
  const palette = make("div");
  palette.className = "theme-wheel-swatches";
  palette.setAttribute("aria-label","Related colors");
  const chips = Array.from({length:12}, () => {
    const chip = button("","theme-wheel-chip");
    chip.addEventListener("click",() => choose(chip.dataset.color));
    palette.append(chip);
    return chip;
  });
  dialog.append(palette);

  function choose(value) {
    if (!validHex(value)) return;
    hsv = hsvFromHex(value,hsv.h);
    seed = value.toLowerCase();
    saveColors();
    update();
  }
  function change(h,s,v) {
    hsv = {h:(h+360)%360,s:clampColor(s),v:clampColor(v)};
    seed = hexFromHsv(hsv.h,hsv.s,hsv.v);
    saveColors();
    update();
  }
  function drawDisc() {
    if (hsv.h === drawnHue) return;
    const context = canvas.getContext("2d");
    if (!context) return;
    const n = canvas.width, frame = context.createImageData(n,n), rgb = hueRgb(hsv.h);
    for(let y=0;y<n;y++) for(let x=0;x<n;x++) {
      const px = (x+.5)/n*2-1, py = (y+.5)/n*2-1;
      if (px*px+py*py>1) continue;
      const [sx,sy] = discToSquare(px,py);
      const s=(sx+1)/2, v=(1-sy)/2, i=(y*n+x)*4;
      for(let j=0;j<3;j++) frame.data[i+j]=Math.round(255*v*(1-s+s*rgb[j]));
      frame.data[i+3]=255;
    }
    context.putImageData(frame,0,0);
    drawnHue=hsv.h;
  }
  function update() {
    ring.setAttribute("aria-valuenow",String(Math.floor(hsv.h)));
    disc.setAttribute("aria-label","Saturation " + Math.round(100*hsv.s) + "%, brightness " + Math.round(100*hsv.v) + "%. Use arrow keys to adjust.");
    const angle=hsv.h*Math.PI/180;
    ringMark.style.left=(50+44*Math.sin(angle))+"%";
    ringMark.style.top=(50-44*Math.cos(angle))+"%";
    const [x,y]=squareToDisc(2*hsv.s-1,1-2*hsv.v);
    discMark.style.left=(50+47*x)+"%";
    discMark.style.top=(50+47*y)+"%";
    swatch.style.backgroundColor=discMark.style.backgroundColor=seed;
    ringMark.style.backgroundColor=hexFromHsv(hsv.h,1,1);
    restore.style.backgroundColor=previous;
    hex.value=seed;
    chips.forEach((chip,i) => {
      const value=hexFromHsv((hsv.h+(i%6-2)*18+360)%360,i<6?.85:.58,i<6?.56:.91);
      chip.style.backgroundColor=chip.dataset.color=value;
      chip.setAttribute("aria-label","Use " + value);
    });
    drawDisc();
  }
  function trackPointer(node, move) {
    let pointer;
    node.addEventListener("pointerdown",e => {
      if(e.button!==0) return;
      pointer=e.pointerId;
      node.setPointerCapture(pointer);
      move(e);
    });
    node.addEventListener("pointermove",e => { if(e.pointerId===pointer) move(e); });
    for(const type of ["pointerup","pointercancel","lostpointercapture"]) {
      node.addEventListener(type,e => { if(e.pointerId===pointer) pointer=undefined; });
    }
  }
  function position(node,e) {
    const box=node.getBoundingClientRect();
    return [(e.clientX-box.left)/box.width*2-1,(e.clientY-box.top)/box.height*2-1];
  }
  trackPointer(ring,e => {
    const [x,y]=position(ring,e);
    change(Math.atan2(x,-y)*180/Math.PI,hsv.s,hsv.v);
  });
  trackPointer(disc,e => {
    const [x,y]=discToSquare(...position(disc,e));
    change(hsv.h,(x+1)/2,(1-y)/2);
  });
  ring.addEventListener("keydown",e => {
    const delta={ArrowLeft:-1,ArrowDown:-1,ArrowUp:1,ArrowRight:1}[e.key];
    if(delta===undefined) return;
    e.preventDefault();
    change(hsv.h+delta*(e.shiftKey?15:1),hsv.s,hsv.v);
  });
  disc.addEventListener("keydown",e => {
    const d={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,1],ArrowDown:[0,-1]}[e.key];
    if(!d) return;
    e.preventDefault();
    const step=e.shiftKey?.1:.01;
    change(hsv.h,hsv.s+d[0]*step,hsv.v+d[1]*step);
  });
  function openWheel() {
    if (dialog.open) return;
    previous=seed;
    hsv=hsvFromHex(seed,hsv.h);
    update();
    dialog.showModal();
  }
  const actions = make("div");
  actions.className = "theme-color-actions";
  const reset = button("Reset color","theme-color-reset");
  const close = button("Done","theme-color-close");
  actions.append(reset,close);
  dialog.append(actions);
  masthead.append(label,dialog);

  function apply() {
    const mode = selected;
    triggerText.textContent = modes.get(mode);
    trigger.setAttribute("aria-label","Theme: " + modes.get(mode));
    for (const [value,item] of entries) item.setAttribute("aria-checked",String(value===mode));
    const palette = mode === "system" ? (system.matches ? "light" : "dark") : mode;
    root.dataset.spoonTheme = palette;
    const colors = paletteFromSeed(seed);
    for (const [name,value] of Object.entries(colors)) root.style.setProperty("--custom-" + name,value);
    root.style.setProperty("--custom-background-ink",foreground(colors.background));
    root.style.setProperty("--custom-surface-ink",foreground(colors.surface));
    root.style.setProperty("--custom-accent-ink",foreground(colors.accent));
    const a = luminance(colors.accent), s = luminance(colors.surface);
    root.style.setProperty("--custom-link", (Math.max(a,s)+.05)/(Math.min(a,s)+.05) >= 4.5 ? colors.accent : foreground(colors.surface));
    root.dataset.spoonCustomScheme = foreground(colors.surface) === "#000000" ? "light" : "dark";
  }
  function saveColors() {
    apply();
    try { localStorage.setItem(colorKey,JSON.stringify(seed)); } catch {}
  }
  close.addEventListener("click",() => dialog.close());
  reset.addEventListener("click",() => {
    seed = defaultSeed;
    hsv=hsvFromHex(seed,hsv.h);
    saveColors();
    update();
  });
  system.addEventListener("change",apply);
  apply();
}
mountPanelTheme();

// CSS hot reload across the visible panel. No API calls or document reload.
const base = new URL("shared/panel-ui/design.css", location.href);
const initial = document.querySelector("[data-panel-design]");
if (initial && "adoptedStyleSheets" in document && "replaceSync" in CSSStyleSheet.prototype) {
  let latest, sheet, pending = false;
  async function refresh() {
    if (pending || document.hidden) return;
    pending = true;
    try {
      const response = await fetch(base, {cache:"no-store"});
      if (!response.ok) return;
      const css = await response.text();
      if (latest === css) return;
      if (!sheet) {
        const first = new CSSStyleSheet();
        first.replaceSync(css);
        document.adoptedStyleSheets = [...document.adoptedStyleSheets, first];
        initial.disabled = true;
        sheet = first;
      } else {
        sheet.replaceSync(css);
      }
      latest = css;
    } catch { /* Keep the last working appearance. */ }
    finally { pending = false; }
  }
  refresh();
  setInterval(refresh, 2000);
  addEventListener("hashchange", refresh);
  document.addEventListener("visibilitychange", refresh);
}


/* Paint a small text range under the mouse, without wrapping or reflowing text. */
function mountLocalTextHover() {
  const highlights = globalThis.CSS?.highlights;
  if (!highlights || !globalThis.Highlight || !Intl.Segmenter ||
      !(document.caretPositionFromPoint || document.caretRangeFromPoint)) return;
  const levelCount = 15, fadeMs = 280, fadeOutMs = 235, leaveMs = 550, tailMs = 700;
  const names = Array.from({length:levelCount}, (_,i) =>
    i === levelCount - 1 ? "spoon-text-hover" : "spoon-text-weight-" + (i + 1));
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  let visibleNode, fadeFrame = 0, nextNodeId = 0;
  const glyphs = new Map(), nodeIds = new WeakMap();
  function sample(entry,now) {
    const elapsed = Math.max(0,now - entry.changed);
    if (entry.active) return Math.min(1,entry.phase + elapsed / fadeMs);
    const t = Math.min(1,elapsed / entry.releaseMs);
    return entry.phase * (1 - t * t * (3 - 2 * t));
  }
  function aimGlyph(entry,active,now,releaseMs = fadeOutMs) {
    if (entry.active === active) return;
    entry.phase = sample(entry,now);
    entry.changed = now;
    entry.active = active;
    if (!active) entry.releaseMs = releaseMs;
  }
  let rendered = names.map(() => []);
  function render(now) {
    if (fadeFrame) cancelAnimationFrame(fadeFrame);
    fadeFrame = 0;
    const groups = names.map(() => []);
    let fading = false;
    for (const [key,entry] of glyphs) {
      const t = sample(entry,now);
      if (!entry.node.isConnected || entry.range.startContainer !== entry.node ||
          (!entry.active && (t === 0 || reducedMotion.matches))) {
        glyphs.delete(key);
        continue;
      }
      const level = reducedMotion.matches ? levelCount - 1 :
        Math.floor(t * t * (3 - 2 * t) * (levelCount - 1));
      groups[level].push(entry.range);
      fading ||= !reducedMotion.matches && (!entry.active || t < 1);
    }
    groups.forEach((ranges,i) => {
      if (ranges.length === rendered[i].length && ranges.every((r,j) => r === rendered[i][j])) return;
      if (ranges.length) highlights.set(names[i],new Highlight(...ranges));
      else highlights.delete(names[i]);
    });
    rendered = groups;
    if (fading) fadeFrame = requestAnimationFrame(render);
  }
  const segmenter = new Intl.Segmenter(undefined, { granularity: "grapheme" });
  const letters = /[\p{L}\p{N}]/u;
  const controls = 'input, textarea, select, [contenteditable]:not([contenteditable="false" i])';
  let frame = 0, point, depthFrame = 0, lastDepthTime = 0;
  let directionAnchor, activeIndex, tail;
  const edge = document.createElement("span");
  edge.className = "spoon-text-edge";
  edge.setAttribute("aria-hidden","true");
  document.body.append(edge);
  function showEdge(rect,rtl) {
    if (edge.hasAttribute("data-active")) return;
    const width = Math.min(20,Math.max(11,rect.height * .45));
    const height = Math.min(5,Math.max(2,rect.height * .14));
    const gap = 3;
    Object.assign(edge.style, {
      left: (rtl ? rect.left - gap - width : rect.right + gap) + "px",
      top: ((rect.top + rect.bottom - height) / 2) + "px",
      width: width + "px", height: height + "px"
    });
    edge.toggleAttribute("data-rtl",rtl);
    edge.setAttribute("data-active","");
  }
  function stopEdge() { edge.removeAttribute("data-active"); }
  let depthX = .7, depthY = .7, aimX = .7, aimY = .7;
  function steerDepth(now) {
    depthFrame = 0;
    const blend = 1 - Math.exp(-Math.max(1,now - lastDepthTime) / 72);
    lastDepthTime = now;
    const settled = Math.hypot(aimX - depthX, aimY - depthY) < .02;
    depthX = settled ? aimX : depthX + (aimX - depthX) * blend;
    depthY = settled ? aimY : depthY + (aimY - depthY) * blend;
    const style = document.documentElement.style;
    style.setProperty("--spoon-depth-x",depthX.toFixed(3));
    style.setProperty("--spoon-depth-y",depthY.toFixed(3));
    if (!settled) depthFrame = requestAnimationFrame(steerDepth);
  }
  function aimDepth(x,y) {
    if (reducedMotion.matches) return;
    directionAnchor ??= {x,y};
    const dx = x - directionAnchor.x, dy = y - directionAnchor.y;
    const length = Math.hypot(dx,dy);
    if (length < 8) return;
    directionAnchor = {x,y};
    const nextX = dx / length, nextY = dy / length;
    if (Math.hypot(nextX - aimX,nextY - aimY) < .16) return;
    aimX = nextX;
    aimY = nextY;
    if (!depthFrame) {
      lastDepthTime = performance.now();
      depthFrame = requestAnimationFrame(steerDepth);
    }
  }
  function clear() {
    stopEdge();
    if (depthFrame) cancelAnimationFrame(depthFrame);
    depthFrame = 0;
    directionAnchor = undefined;
    activeIndex = undefined;
    point = undefined;
    if (frame) cancelAnimationFrame(frame);
    frame = 0;
    visibleNode = undefined;
    tail = undefined;
    glyphs.clear();
    render(performance.now());
  }
  function leaveGlyphs(x,y) {
    if (frame) cancelAnimationFrame(frame);
    frame = 0;
    point = undefined;
    const now = performance.now();
    const rect = tail?.range.startContainer === tail?.node && tail?.node.isConnected
      ? tail.range.getBoundingClientRect() : undefined;
    const distance = rect ? (tail.rtl ? rect.left - x : x - rect.right) : NaN;
    const pastEnd = !reducedMotion.matches && rect?.width > 0 &&
      y >= rect.top && y <= rect.bottom && distance > 0 && distance <= 20;
    for (const entry of glyphs.values()) aimGlyph(entry,false,now,pastEnd ? tailMs : leaveMs);
    if (pastEnd && glyphs.size) {
      // Only real glyphs are painted. A short space past the end keeps their
      // direction responsive while the existing relief fades to zero.
      showEdge(rect,tail.rtl);
      aimDepth(x,y);
    } else {
      tail = undefined;
      if (depthFrame) cancelAnimationFrame(depthFrame);
      depthFrame = 0;
      directionAnchor = undefined;
    }
    render(now);
  }
  function paint() {
    frame = 0;
    if (!point) return;
    const {x,y,target} = point;
    const caret = document.caretPositionFromPoint?.(x,y) ?? document.caretRangeFromPoint?.(x,y);
    const node = caret?.offsetNode ?? caret?.startContainer;
    const offset = caret?.offset ?? caret?.startOffset;
    if (node?.nodeType !== 3 || !node.parentElement || !target.contains(node) ||
        node.parentElement.closest(controls)) return leaveGlyphs(x,y);

    const segments = segmenter.segment(node.data);
    const segmentAt = index => index >= 0 && index < node.length ? segments.containing(index) : undefined;
    function letter(part) {
      if (!part || !letters.test(part.segment)) return;
      const range = document.createRange();
      range.setStart(node,part.index);
      range.setEnd(node,part.index + part.segment.length);
      const rect = range.getBoundingClientRect();
      if (rect.width <= 0 || rect.top > y || rect.bottom < y) return;
      return {range,rect};
    }
    let candidate = [segmentAt(offset), segmentAt(offset - 1)].find(part => {
      const match = letter(part);
      return match && x >= match.rect.left && x <= match.rect.right;
    });
    if (!candidate) return leaveGlyphs(x,y);
    stopEdge();
    // Keep a glyph through tiny boundary crossings, but never in empty space.
    if (visibleNode === node && activeIndex !== undefined && candidate.index !== activeIndex) {
      const current = segmentAt(activeIndex);
      const old = letter(current);
      if (old && x >= old.rect.left - 1.25 && x <= old.rect.right + 1.25) candidate = current;
    }
    activeIndex = candidate.index;
    aimDepth(x,y);

    const local = [segmentAt(candidate.index - 1), candidate,
      segmentAt(candidate.index + candidate.segment.length)]
      .map(letter).filter(Boolean).map(match => match.range);
    const end = local.at(-1);
    tail = end && !letters.test(node.data.slice(end.endOffset))
      ? {node,range:end,rtl:getComputedStyle(node.parentElement).direction === "rtl"} : undefined;
    const now = performance.now();
    if (!nodeIds.has(node)) nodeIds.set(node,++nextNodeId);
    const id = nodeIds.get(node), activeKeys = new Set();
    for (const range of local) {
      const key = id + ":" + range.startOffset + ":" + range.endOffset;
      activeKeys.add(key);
      if (!glyphs.has(key)) glyphs.set(key,{range,node,phase:0,changed:now,active:true});
    }
    for (const [key,entry] of glyphs) aimGlyph(entry,activeKeys.has(key),now);
    visibleNode = node;
    render(now);
  }
  document.addEventListener("pointermove", e => {
    if (e.pointerType !== "mouse" || e.buttons || !(e.target instanceof Element) ||
        e.target.closest(controls)) return clear();
    point = {x:e.clientX,y:e.clientY,target:e.target};
    if (!frame) frame = requestAnimationFrame(paint);
  }, {passive:true});
  document.addEventListener("pointerdown",clear,{passive:true});
  document.documentElement.addEventListener("pointerleave",() => leaveGlyphs());
  document.addEventListener("scroll",clear,{capture:true, passive:true});
  addEventListener("blur",clear);
  addEventListener("hashchange",clear);
}
mountLocalTextHover();


/* Paint only the generated Python example; never inspect key fields. */
function apiPythonTokens(source) {
  const pattern = /(?<comment>#[^\r\n]*)|(?<string>"(?:\\.|[^"\\\r\n])*"|'(?:\\.|[^'\\\r\n])*')|(?<word>[A-Za-z_]\w*)|(?<number>\d+(?:\.\d+)?)|(?<plain>[^])/g;
  return Array.from(source.matchAll(pattern), match => {
    const {comment,string,word,number} = match.groups;
    const tail = source.slice(match.index + match[0].length);
    const kind = comment ? "comment" : string ? "string" : number ? "number" :
      word && /^(from|import|as|True|False|None|return|def|class)$/.test(word) ? "keyword" :
      word && /^\s*\(/.test(tail) ? "call" : "";
    return {text:match[0],kind};
  });
}
function mountApiExampleColors() {
  const app = document.querySelector("#app-view");
  if (!app) return;
  function connect() {
    const sample = app.querySelector("#api pre[data-example]");
    if (!sample) return false;
    // Start collapsed once; native disclosure still handles later clicks.
    if (sample.parentElement?.matches("details")) sample.parentElement.open = false;
    let last;
    function paint() {
      const source = sample.textContent;
      if (!source || (last === source && sample.childElementCount)) return;
      const parts = apiPythonTokens(source);
      if (!parts.some(part => part.kind)) return;
      last = source;
      sample.replaceChildren(...parts.map(({text,kind}) => {
        if (!kind) return document.createTextNode(text);
        const token = document.createElement("span");
        token.dataset.apiToken = kind;
        token.textContent = text;
        return token;
      }));
    }
    new MutationObserver(paint).observe(sample,{childList:true,subtree:true,characterData:true});
    paint();
    return true;
  }
  if (connect()) return;
  const mount = new MutationObserver(() => { if (connect()) mount.disconnect(); });
  mount.observe(app,{childList:true,subtree:true});
}
mountApiExampleColors();



/* Present the existing API guide sections as one in-page menu bar. */
function mountApiGuideBar() {
  const app = document.querySelector("#app-view");
  if (!app) return;
  function connect() {
    const api = app.querySelector("#api");
    if (!api) return false;
    const list = api.querySelector(":scope > [data-models]");
    const heading = list?.previousElementSibling;
    if (!heading?.matches("h2") || heading.textContent.trim() !== "Models") return false;
    const disclosures = [...api.querySelectorAll(":scope > details")];
    const labels = ["Models","Python example","Endpoints and limits","Legacy operator WebSocket","Auto routing and browser groups"];
    const sources = labels.slice(1).map(label => disclosures.find(
      details => details.querySelector(":scope > summary")?.textContent.trim() === label));
    if (sources.some(source => !source)) return false;
    const routingIndex = labels.length - 1, routingBox = sources.at(-1);
    const bar = document.createElement("div"), panels = document.createElement("div");
    bar.className = "spoon-api-guide-bar";
    panels.className = "spoon-api-guide-panels";
    bar.setAttribute("role","group");
    bar.setAttribute("aria-label","API guide options");
    api.insertBefore(bar,heading);
    api.insertBefore(panels,heading);
    const buttons = [], views = [];
    let active = -1;
    function select(index) {
      active = active === index ? -1 : index;
      buttons.forEach((button,i) => {
        button.setAttribute("aria-expanded",String(i === active));
        views[i].hidden = i !== active;
      });
      // Keep the original details element; its open/toggle state drives polling.
      routingBox.open = active === routingIndex;
    }
    for (const [i,label] of labels.entries()) {
      const button = document.createElement("button"), view = document.createElement("section");
      button.type = "button";
      button.textContent = label;
      button.id = "spoon-api-guide-button-" + i;
      view.id = "spoon-api-guide-panel-" + i;
      view.className = "spoon-api-guide-panel";
      view.hidden = true;
      view.setAttribute("aria-labelledby",button.id);
      button.setAttribute("aria-controls",view.id);
      button.setAttribute("aria-expanded","false");
      button.addEventListener("click",() => select(i));
      buttons.push(button);
      views.push(view);
      bar.append(button);
      panels.append(view);
      if (i === 0) view.append(list);
      else if (i === routingIndex) {
        view.classList.add("spoon-api-routing-pane");
        routingBox.open = false;
        view.append(routingBox);
      } else {
        const source = sources[i-1];
        view.append(...[...source.children].filter(child => !child.matches("summary")));
        source.remove();
      }
    }
    heading.remove();
    bar.addEventListener("keydown",event => {
      const i = buttons.indexOf(event.target);
      if (i < 0 || !["ArrowLeft","ArrowRight","Home","End"].includes(event.key)) return;
      const rtl = getComputedStyle(bar).direction === "rtl";
      const step = (event.key === "ArrowRight" ? 1 : -1) * (rtl ? -1 : 1);
      const next = event.key === "Home" ? 0 : event.key === "End" ? buttons.length-1 :
        (i + step + buttons.length) % buttons.length;
      event.preventDefault();
      buttons[next].focus();
    });
    new MutationObserver(() => { if (api.hidden && active >= 0) select(active); })
      .observe(api,{attributes:true,attributeFilter:["hidden"]});
    return true;
  }
  if (connect()) return;
  const observer = new MutationObserver(() => { if (connect()) observer.disconnect(); });
  observer.observe(app,{childList:true,subtree:true});
}
mountApiGuideBar();


/* Arrange the existing overview without changing the graph or its data. */
function mountBrainOverviewLayout() {
  const app = document.querySelector("#app-view");
  if (!app) return;
  function connect() {
    const body = app.querySelector("#brain > [data-body]");
    if (!body) return false;
    let reportOpen = false;
    function arrange() {
      const graph = body.querySelector(":scope > .br-sky");
      if (!graph) return;
      if (graph !== body.firstElementChild) body.insertBefore(graph,body.firstElementChild);
      const graphTitle = graph.querySelector(".br-graphbar strong");
      if (graphTitle?.textContent === "Graph view") graphTitle.textContent = "Knowledge map";
      const legend = graph.querySelector(":scope > .br-map-key");
      if (legend && !graph.querySelector(".spoon-brain-map-help")) {
        const help = document.createElement("small");
        help.className = "spoon-brain-map-help";
        help.textContent = "This map shows recorded connections. Play replays them; it does not start a new learning run.";
        legend.after(help);
      }
      const stats = body.querySelector(":scope > .br-stats");
      if (stats && !body.querySelector(":scope > .spoon-brain-summary-title")) {
        const title = document.createElement("h3");
        title.className = "spoon-brain-summary-title";
        title.textContent = "Summary";
        stats.before(title);
        const names = new Map([
          ["Interactions","Recorded interactions"],["With context","Used prior context"],
          ["Indexed vectors","Search index entries"],["Avg. lookup","Avg. memory lookup"]
        ]);
        for (const label of stats.querySelectorAll("small")) {
          if (names.has(label.textContent)) label.textContent = names.get(label.textContent);
        }
      }
      const report = [...body.querySelectorAll(":scope > .br-routing")].find(section =>
        section.querySelector("h3")?.textContent.includes("Last 24 hours"));
      if (report) {
        const details = document.createElement("details"), summary = document.createElement("summary");
        details.className = "spoon-brain-detail";
        details.open = reportOpen;
        summary.textContent = "Detailed metrics";
        details.append(summary);
        report.before(details);
        details.append(report);
        details.addEventListener("toggle",() => { if (details.isConnected) reportOpen = details.open; });
      }
    }
    new MutationObserver(arrange).observe(body,{childList:true});
    arrange();
    return true;
  }
  if (connect()) return;
  const observer = new MutationObserver(() => { if (connect()) observer.disconnect(); });
  observer.observe(app,{childList:true,subtree:true});
}
mountBrainOverviewLayout();
