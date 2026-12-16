// Animate the existing sign-in panel expanding only after a successful unlock.
function morphSignInToPanel() {
  const app = document.querySelector("#app-view");
  if (!app) return;
  let before;
  app.addEventListener("submit",event => {
    const form = event.target;
    if (form.id !== "unlock" || form.hidden) return;
    const panel = form.closest(".page-panel");
    if (panel) before = {panel,w:panel.offsetWidth,h:panel.offsetHeight};
  },true);
  function watch() {
    const form = app.querySelector("#unlock");
    if (!form) return false;
    new MutationObserver(() => {
      if (!form.hidden || !before) return;
      const {panel,w,h} = before;
      before = undefined;
      if (document.hidden || matchMedia("(prefers-reduced-motion: reduce)").matches ||
          typeof panel.animate !== "function" || !panel.isConnected) return;
      const x = Math.max(0,(panel.offsetWidth-w)/2), y = Math.max(0,(panel.offsetHeight-h)/2);
      if (x+y < 2) return;
      panel.animate([
        {clipPath:`inset(${y}px ${x}px round 26px)`},
        {clipPath:"inset(0px 0px round 26px)"}
      ],{duration:720,easing:"cubic-bezier(.22,.72,.24,1)"});
    }).observe(form,{attributes:true,attributeFilter:["hidden"]});
    return true;
  }
  if (watch()) return;
  const mount = new MutationObserver(() => { if (watch()) mount.disconnect(); });
  mount.observe(app,{childList:true,subtree:true});
}
morphSignInToPanel();

// Hide the redundant expiry banner only while the password form is visible.
function hideExpiredSignInNotice() {
  const panel = document.querySelector("#app-view");
  if (!panel) return;
  const clean = () => {
    const form = panel.querySelector("#unlock");
    const status = panel.querySelector("#status");
    if (form && !form.hidden && status &&
        /^Panel session expired\. Sign in again\.(?: Trace [a-f0-9]+)?$/i.test(status.textContent.trim())) {
      status.textContent = "";
    }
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
hideExpiredSignInNotice();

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
