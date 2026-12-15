const {execFileSync} = require("node:child_process");
const http = require("node:http");
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");
const root = path.resolve(__dirname, "../server/web");
const prefix = "/spoon2/panel/";
const release = "v-0123456789abcdef/";
const now = new Date().toISOString();
const devices = [{id:"laptop-id", name:"laptop", kind:"windows_bridge", registered:true, online:true, last_seen:now},
                 {id:"test-id", name:"test", kind:"windows_bridge", registered:true, online:false}];
const mime = {js:"text/javascript",css:"text/css",html:"text/html",png:"image/png"};
for (let i=0; i<20; i++) devices.push({id:`extra-${i}`,name:`Device ${i}`,kind:"windows_bridge"});
let panelUnlocked = true;
const server = http.createServer((req,res)=>{
  if (req.url === "/spoon2/api/panel-session") {
    panelUnlocked = req.headers["x-spoon2-session"] === "open";
    res.setHeader("Content-Type","application/json");
    res.end(JSON.stringify({ok:true}));
    return;
  }
  if(req.url === "/spoon2/api/devices") {
    if (!panelUnlocked) res.statusCode = 401;
    res.setHeader("Content-Type","application/json");
    res.end(JSON.stringify(panelUnlocked ? {devices} : {error:"unauthorized"}));
    return;
  }
  const relative = req.url.startsWith(prefix) ? req.url.slice(prefix.length) || "index.html" : "";
  const asset = path.resolve(root, relative.replace(new RegExp("^" + release), ""));
  const type = mime[path.extname(asset).slice(1)];
  if (!asset.startsWith(root + path.sep) || !type || !fs.existsSync(asset)) {
    res.writeHead(404);
    res.end();
    return;
  }
  res.setHeader("Content-Type", type);
  const content = fs.readFileSync(asset);
  res.end(relative === "index.html" ? content.toString().replaceAll("__PANEL_ASSETS__", release) : content);
});
async function inspectMenus(browser) {
  const page = await browser.newPage();
  const url = "https://example.test/menus";
  const script = fs.readFileSync(path.resolve(__dirname, "../server/menu.js"), "utf8");
  await page.route(url, route => route.fulfill({contentType:"text/html", body:`
    <button id="open" aria-haspopup="menu" onclick="document.querySelector('#nested').hidden=false">Settings</button>
    <button id="nested" aria-haspopup="menu" hidden onclick="document.querySelector('section').hidden=false">Models</button>
    <section hidden role="menu" onclick="document.title=event.target.innerText;this.hidden=true">
      <button role="menuitem">Fast</button><button role="menuitem">Pro</button>
      <button role="menuitem" disabled>Paid</button><button role="menuitem" aria-disabled="true">Locked</button>
      <button role="menuitem" hidden>Hidden</button>
    </section>`}));
  await page.goto(url);
  await page.evaluate(`window.recording = (${script})({url:location.href,key:"stop"});true`);
  for (const selector of ["#open","#nested","text=Fast"]) await page.click(selector);
  const {choices} = await page.evaluate(() => window.recording);
  assert.deepEqual(choices.map(i => i.name), ["Fast","Pro"]);
  assert.equal(choices[1].steps.length, 3);
  const run = steps => page.evaluate(`(${script})(${JSON.stringify({url,steps})})`);
  assert.deepEqual(await run(choices[1].steps), {ok:true});
  assert.equal(await page.title(), "Pro");
  await page.setContent(`<button aria-label="Reasoning effort" aria-expanded="false"
    onclick="this.ariaExpanded='true';document.querySelector('div').hidden=false">Medium</button>
    <div role="dialog" aria-label="Reasoning effort" hidden>
      <input type="range" min="0" max="2" step="1" value="1" aria-label="Power" style="opacity:0">
    </div>`);
  await page.evaluate(`window.recording = (${script})({url:location.href,key:"stop"});true`);
  await page.locator("button").click();
  await page.locator("input").press("ArrowRight");
  const levels = await page.evaluate(() => window.recording);
  assert.deepEqual(levels.choices.map(c => c.steps.at(-1)[1]), ["0","1","2"]);
  assert.equal(levels.choices[0].steps.length, 2);
  assert.deepEqual(await run(levels.choices[0].steps), {ok:true});
  assert.equal(await page.locator("input").inputValue(), "0");
  // The fieldset and its range can share a label. Simulate a delayed
  // preference restore replacing the slider after the first input event.
  await page.evaluate(() => {
    const slider = document.querySelector("input");
    const parent = document.createElement("fieldset");
    parent.ariaLabel = "Power";
    slider.replaceWith(parent);
    parent.append(slider);
    slider.oninput = () => setTimeout(() => {
      const replacement = slider.cloneNode();
      replacement.value = "0";
      slider.replaceWith(replacement);
    },50);
  });
  assert.deepEqual(await run(levels.choices[2].steps), {ok:true,resets:1});
  assert.equal(await page.locator("input").inputValue(), "2");
  await page.evaluate(() => {
    const slider = document.querySelector("input");
    slider.oninput = () => { slider.value = "2"; };
  });
  const blocked = await run(levels.choices[1].steps);
  assert.equal(blocked.detail,"range_unstable");
  assert.equal(blocked.step,2);
  assert.equal(blocked.error,"option_missing");
  assert.equal((await run([['[aria-label="Power"]','9']])).detail,"range_invalid");
  await page.close();
}

async function inspectRules(browser) {
  const [detect, recover] = JSON.parse(execFileSync("python", ["-c",
    "from site_rules import DETECT, RECOVER; import json; print(json.dumps([DETECT, RECOVER]))"],
    {cwd:path.resolve(__dirname, "../server"), encoding:"utf8"}));
  const page = await browser.newPage();
  const url = "https://example.test/rules";
  await page.route(url, route => route.fulfill({contentType:"text/html",
    body:'<div hidden class="error">Hidden</div><div class="notice">Visible</div>'}));
  await page.goto(url);
  const availability = execFileSync("python", ["-c", "from site_browser_actions import AVAILABILITY; print(AVAILABILITY)"],
    {cwd:path.resolve(__dirname, "../server"), encoding:"utf8"});
  const checkSite = () => page.evaluate(`(${availability})(location.href)`);
  assert.equal(await checkSite(), null);
  await page.context().setOffline(true);
  await page.waitForFunction(() => !navigator.onLine);
  assert.deepEqual(await checkSite(), {unavailable:true});
  await page.context().setOffline(false);
  await page.waitForFunction(() => navigator.onLine);
  const match = selectors => page.evaluate(`(${detect})(location.href,${JSON.stringify(selectors)})`);
  assert.equal(await match([".error"]), null);
  assert.deepEqual(await match([".error",".notice","div"]), {hit:1});
  assert.deepEqual(await match(["["]), {error:"invalid_selector"});
  await page.evaluate(async () => { await caches.open("sample"); document.cookie = "test=yes"; });
  assert.equal(await page.evaluate(`(${recover})("https://different.test/", "clear_reload")`), false);
  assert.deepEqual(await page.evaluate(() => caches.keys()), ["sample"]);
  const loaded = page.waitForEvent("load");
  await page.evaluate(`(${recover})(location.href,"clear_reload")`);
  await loaded;
  assert.deepEqual(await page.evaluate(() => caches.keys()), []);
  assert.equal(await page.evaluate(() => document.cookie), "test=yes");
  await page.evaluate(() => {
    sessionStorage.setItem("sample", "1");
    localStorage.setItem("sample", "1");
  });
  const session = await page.context().newCDPSession(page);
  await session.send("Storage.clearDataForOrigin", {origin:new URL(url).origin, storageTypes:"cookies,local_storage"});
  const signedOut = page.waitForEvent("load");
  await page.evaluate(`(${recover})(location.href,"sign_out")`);
  await signedOut;
  assert.deepEqual(await page.evaluate(() => [document.cookie, localStorage.length, sessionStorage.length]), ["",0,0]);
  await page.close();
}

async function inspectIdleGuard(browser) {
  const script = execFileSync("python", ["-c", "from browser_tabs import IDLE_CHECK; print(IDLE_CHECK)"], {
    cwd: path.resolve(__dirname, "../server"), encoding: "utf8",
  });
  const page = await browser.newPage();
  const idle = () => page.evaluate(`(${script})({url:location.href, ms:900000})`);
  assert.equal(await idle(), false);
  await page.evaluate(() => {
    Object.defineProperty(document, "hidden", {value:true});
    document.hasFocus = () => false;
    performance.getEntriesByType = () => [{name:"hidden", startTime:-910000}];
  });
  assert.equal(await idle(), true);
  for (const html of ['<textarea>draft</textarea>', '<div contenteditable="true">draft</div>',
                      '<dialog open></dialog>', '<section aria-busy="true"></section>', '<input value="draft">']) {
    await page.setContent(html);
    assert.equal(await idle(), false, html);
  }
  await page.setContent('<div contenteditable="true"><p><br></p></div>');
  assert.equal(await idle(), true);
  await page.route("https://ecogpt.com/", route => route.fulfill({contentType:"text/html",
    body:'<dialog open aria-modal="true"><form><input type="email"></form></dialog>'}));
  await page.goto("https://ecogpt.com/");
  await page.evaluate(() => {
    Object.defineProperty(document,"hidden",{value:true});
    document.hasFocus = () => false;
    performance.getEntriesByType = () => [{name:"hidden",startTime:-910000}];
  });
  const apiIdle = () => page.evaluate(`(${script})({url:location.href,ms:4000,apiChat:true})`);
  assert.equal(await idle(),false);
  assert.equal(await apiIdle(),true);
  await page.locator("input").fill("draft@example.test");
  assert.equal(await apiIdle(),false);
  const project = "https://chats-ai.fastpass-panel.ir/g/test/c/1";
  await page.route(project, route => route.fulfill({contentType:"text/html",body:
    '<section data-talvt-turn-state="complete"><p data-response-body>Done</p></section>' +
    '<iframe hidden title="DIL execution sandbox" sandbox="allow-scripts"></iframe>'}));
  await page.goto(project);
  await page.evaluate(() => {
    Object.defineProperty(document,"hidden",{value:true});
    document.hasFocus = () => false;
    performance.getEntriesByType = () => [{name:"hidden",startTime:-910000}];
  });
  assert.equal(await idle(),false);
  assert.equal(await apiIdle(),true);
  await page.locator("section").evaluate(el => el.dataset.talvtTurnState = "in_progress");
  assert.equal(await apiIdle(),false);
  await page.locator("section").evaluate(el => el.dataset.talvtTurnState = "complete");
  await page.locator("iframe").evaluate(el => el.hidden = false);
  assert.equal(await apiIdle(),false);
  await page.locator("iframe").evaluate(el => {el.hidden = true; el.title = "Other";});
  assert.equal(await apiIdle(),false);
  await page.setContent("");
  await page.evaluate(() => { performance.getEntriesByType = () => []; });
  assert.equal(await idle(), false);
  await page.close();
}

async function inspectBrowserActions(browser) {
  const script = execFileSync("python", ["-c", "from site_browser_actions import COMMAND; print(COMMAND)"], {
    cwd: path.resolve(__dirname, "../server"), encoding: "utf8",
  });
  const page = await browser.newPage();
  const url = "https://example.test/chat";
  await page.route(url, route => route.fulfill({contentType:"text/html", body:
    '<textarea id="composer"></textarea><button id="send">Send</button><div id="answer"></div>'
  }));
  await page.goto(url);
  await page.evaluate(() => {
    document.querySelector("#send").onclick = () => {
      history.pushState({}, "", "/chat/new-conversation");
      document.querySelector("#answer").textContent = document.querySelector("#composer").value;
    };
  });
  const execute = fields => page.evaluate(`(${script})(${JSON.stringify({url, check:false, ...fields})})`);
  assert.deepEqual(await execute({kind:"input-box", selector:"#composer", check:true, message:"hello"}), {ok:true});
  assert.equal(await page.locator("#composer").inputValue(), "");
  assert.deepEqual(await execute({kind:"input-box", selector:"#composer", url:"https://different.test/chat"}),
    {error:"wrong_tab"});
  assert.deepEqual(await execute({kind:"input-box", selector:"#composer", message:"سلام"}), {ok:true});
  assert.deepEqual(await execute({kind:"send-button", selector:"#send"}), {ok:true});
  assert.equal(new URL(page.url()).pathname, "/chat/new-conversation");
  assert.deepEqual(await execute({kind:"answer-box", selector:"#answer"}), {ok:true, answer:"سلام"});
  await page.setContent(`<div data-role="assistant">
    <div class="answer-measure"><p>123456</p></div><div><button>Copy</button></div>
    <div class="sponsored-footer-slot">Promotion 999999</div></div>`);
  const reply = (final = false) => execute({kind:"answer-box", selector:"[data-role=assistant]", final});
  assert.equal((await reply()).answer, "123456");
  await page.locator(".answer-measure").evaluate(el => {
    el.innerHTML = "<p>123456</p><p>More text</p>";
    el.dataset.streaming = "true";
  });
  assert.equal((await reply(true)).answer, undefined);
  assert.match((await reply()).answer, /More text/);
  const eco = "https://ecogpt.com/";
  await page.route(eco, route => route.fulfill({contentType:"text/html", body:
    '<div data-role="assistant"><div>Thinking</div></div><button data-testid="composer-stop">Stop</button>'}));
  await page.goto(eco);
  const readEco = () => execute({url:eco,kind:"answer-box",selector:"[data-role=assistant]",snapshot:true});
  assert.deepEqual(await readEco(),{ok:true,answer:"",count:1,busy:true,waitingForBody:true});
  await page.locator("[data-role=assistant]").evaluate(el => {
    el.innerHTML = '<div data-prose>Thinking</div><div>Copy</div>';
  });
  assert.deepEqual(await readEco(),{ok:true,answer:"Thinking",count:1,busy:true});
  await page.locator("button").evaluate(el => el.remove());
  assert.deepEqual(await readEco(),{ok:true,answer:"Thinking",count:1,busy:false});
  await page.evaluate(() => document.body.append(document.querySelector('[data-role=assistant]').cloneNode(true)));
  const lastOnly = await execute({url:eco,kind:"answer-box",snapshot:true,
    selector:":nth-last-child(1 of [data-role=assistant])"});
  assert.deepEqual(lastOnly,{ok:true,answer:"Thinking",count:2,busy:false});
  await page.setContent('<div id="card" contenteditable="true"></div><button id="submit">Send</button>');
  await page.evaluate(() => {
    const editor = document.querySelector("#card");
    editor.onpaste = event => {
      event.preventDefault();
      const text = event.clipboardData.getData("text/plain");
      if (editor.pmViewDesc) {
        const block = editor.pmViewDesc.node.firstChild;
        block.childCount = 2;
        block.lastChild = {isText:true,text,marks:[]};
        editor.append(text);
        return;
      }
      editor.innerHTML = '<span data-composer-pasted-text contenteditable="false">preview</span>';
      const node = {type:{name:"pasted_text"},attrs:{text}};
      editor.firstChild.pmViewDesc = {node};
      editor.pmViewDesc = {node:{childCount:1,firstChild:{childCount:1,type:{name:"paragraph"},firstChild:node}}};
    };
  });
  const toolTurn = {url:eco,toolPrompt:"Follow tool_choice. Allowed names: weather",message:"user: test\n" + "abc ".repeat(15000)};
  assert.deepEqual(await execute({...toolTurn,kind:"input-box",selector:"#card"}),{ok:true});
  assert.match(await page.locator("#card").innerText(),/Follow tool_choice/);
  const send = {...toolTurn,kind:"send-button",selector:"#submit",composer:"#card"};
  assert.deepEqual(await execute(send),{ok:true});
  await page.locator("#card").evaluate(e => e.pmViewDesc.node.firstChild.lastChild.text += "changed");
  assert.equal((await execute(send)).reason,"before_click");
  await page.goto(url);
  await page.setContent(`<div contenteditable="true" id="editor"><p><br></p></div>
    <button id="submit" disabled>Send</button><dialog><input value="untouched"></dialog>`);
  await page.evaluate(() => {
    const editor = document.querySelector("#editor");
    const submit = document.querySelector("#submit");
    editor.addEventListener("paste", event => {
      event.preventDefault();
      editor.querySelector("p").textContent += event.clipboardData.getData("text/plain");
      submit.disabled = false;
    });
    submit.onclick = () => { submit.dataset.sent = editor.innerText; };
    document.querySelector("dialog").showModal();
  });
  const challenge = {kind:"input-box", selector:"#editor", message:"123456", requireEmpty:true};
  assert.deepEqual(await execute(challenge), {ok:true});
  assert.deepEqual(await execute(challenge), {error:"input_not_empty"});
  assert.deepEqual(await execute({kind:"send-button", selector:"#submit"}), {ok:true});
  assert.equal(await page.locator("#submit").getAttribute("data-sent"), "123456");
  assert.equal(await page.locator("dialog input").inputValue(), "untouched");
  assert.equal(await page.locator("dialog:modal").count(), 1);
  await page.evaluate(() => {
    document.querySelector("dialog").close();
    const editor = document.querySelector("#editor");
    editor.style.whiteSpace = "pre-wrap";
    editor.querySelector("p").textContent = "";
    document.execCommand = (_,__,text) => { editor.textContent = text.split("\n")[0]; };
  });
  const multiline = 'سلام\n\nReturn {"content":"hi","tool_calls":[]}';
  assert.deepEqual(await execute({...challenge,message:multiline}), {ok:true});
  assert.equal(await page.locator("#editor").innerText(), multiline);
  await page.evaluate(() => { document.querySelector("dialog").showModal(); });
  const guarded = {kind:"send-button",selector:"#submit",composer:"#editor",message:"next"};
  assert.equal((await execute(guarded)).reason, "before_click");
  assert.deepEqual(await execute({kind:"input-box",selector:"#editor",clearDraft:true}), {ok:true});
  assert.deepEqual(await execute({...challenge,message:"next"}), {ok:true});
  assert.deepEqual(await execute(guarded), {ok:true});
  assert.equal(await page.locator("#submit").getAttribute("data-sent"), "next");
  assert.equal(await page.locator("dialog input").inputValue(), "untouched");
  // A rich editor may render a 60k paste as an atomic card with a short preview.
  await page.setContent('<div id="editor" contenteditable="true"></div><button id="submit">Send</button>');
  await page.evaluate(() => {
    const editor = document.querySelector("#editor");
    editor.onpaste = event => {
      event.preventDefault();
      editor.innerHTML = '<p><span data-composer-pasted-text contenteditable="false">preview</span><img class="ProseMirror-separator"></p>';
      const node = {type:{name:"pasted_text"},attrs:{text:event.clipboardData.getData("text/plain")}};
      editor.querySelector("span").pmViewDesc = {node};
      editor.pmViewDesc = {node:{childCount:1,firstChild:{childCount:1,type:{name:"paragraph"},firstChild:node}}};
    };
    document.querySelector("#submit").onclick = () => document.body.dataset.sent = "yes";
  });
  const large = "سلام\n" + "abc ".repeat(15000);
  assert.deepEqual(await execute({...challenge,message:large}), {ok:true});
  assert.equal((await execute({...challenge,clearDraft:true,apiDraft:true})).reason,"protected_draft");
  assert.equal((await execute({...guarded,message:large+"x"})).reason,"before_click");
  assert.equal(await page.locator("body").getAttribute("data-sent"),null);
  assert.deepEqual(await execute({...guarded,message:large}),{ok:true});
  await page.evaluate(() => document.querySelector("#editor").pmViewDesc.node.childCount++);
  assert.equal((await execute({...guarded,message:large})).reason,"before_click");
  await page.close();
}

async function inspectFastpassProject(browser) {
  const [editor, clean, command, learn] = JSON.parse(execFileSync("python", ["-c", [
    "import json", "from sites import FASTPASS_EDITOR", "from api.page_pool import CLEAN",
    "from site_browser_actions import COMMAND", "from site_action_learning import LEARN",
    "print(json.dumps([FASTPASS_EDITOR, CLEAN, COMMAND, LEARN]))"
  ].join("\n")], {cwd:path.resolve(__dirname, "../server"), encoding:"utf8"}));
  const page = await browser.newPage();
  const url = "https://chats-ai.fastpass-panel.ir/g/example/project";
  await page.route(url, route => route.fulfill({contentType:"text/html", body:
    '<form><div data-composer-input><div class="ProseMirror" contenteditable="true" aria-label="New chat in Demo"></div></div>' +
    '<button aria-label="Send" type="button" onclick="window.sent++">Send</button></form>' +
    '<button id="outside" onclick="window.sent++">Send</button>'
  }));
  await page.goto(url);
  const run = (script, args) => page.evaluate(`(${script})(${JSON.stringify({url,...args})})`);
  const input = {kind:"input-box",selector:editor};
  assert.equal(await run(clean, input), "ready");
  const menu = fs.readFileSync(path.resolve(__dirname, "../server/menu.js"), "utf8");
  const steps = [['[aria-label="Select\\ ChatGPT\\ model"]'],
    ['[data-model-picker-view-toggle="true"][role="menuitem"]'], ['[role="menuitemradio"]', "GPT-6.2"]];
  await page.evaluate(() => {
    document.querySelector("form").insertAdjacentHTML("beforeend",
      '<button type="button" aria-label="Select ChatGPT model" aria-expanded="false">GPT-6.2</button>');
  });
  assert.deepEqual(await run(menu, {steps}), {ok:true, modelAlreadySelected:true});
  const recover = {...input, recoverProbe:true};
  const probe = "<span data-prompt-literal-paste>Reply with exactly the number below and nothing else.<br><br>123456</span>";
  const fill = html => page.locator(editor).evaluate((box, html) => box.innerHTML = "<p>" + html + "</p>", html);
  await fill(probe);
  assert.equal(await run(clean, recover), "draft");
  await page.evaluate(() => {
    Object.defineProperty(document,"hidden",{value:true});
    document.hasFocus = () => false;
    performance.getEntriesByType = () => [{name:"hidden"}];
  });
  assert.equal(await run(clean, input), "draft");
  for (const extra of ["!", "<img>", "<span contenteditable=false></span>"]) {
    await fill(probe + extra);
    assert.equal(await run(clean, recover), "draft");
  }
  await fill(probe);
  assert.equal(await run(clean, recover), "probe_cleared");
  assert.equal(await run(clean, input), "ready");
  const hash = require("node:crypto").createHash("sha256").update("old input").digest("hex");
  const echoed = {...recover, completed:[hash]};
  await fill("old input!");
  assert.equal(await run(clean, echoed), "draft");
  assert.equal(await run(clean, {...input, recoverEcho:true, completed:[hash]}), "draft");
  await fill("old input");
  assert.equal(await run(clean, recover), "draft");
  assert.equal(await run(clean, {...input, recoverEcho:true, completed:[hash]}), "echo_cleared");
  await fill("old input");
  assert.equal(await run(clean, echoed), "echo_cleared");
  assert.equal(await run(clean, input), "ready");
  await page.evaluate(`void (${learn})(${JSON.stringify({url,key:"lesson",challenge:"123456"})})`);
  assert.equal(await page.evaluate(() => window.lesson.probe("input")), editor);
  await page.evaluate(() => { window.lesson(); window.sent = 0; });
  assert.deepEqual(await run(command, {...input, check:true}), {ok:true});
  assert.deepEqual(await run(command, {...input, message:"hello", requireEmpty:true}), {ok:true});
  assert.equal(await run(clean, input), "draft");
  await page.locator(editor).evaluate(el => el.ariaLabel = "Ask ChatGPT");
  const send = {kind:"send-button", composer:editor, message:"hello"};
  assert.deepEqual(await run(command, {...send,selector:"#outside"}), {error:"element_missing"});
  assert.deepEqual(await run(command, {...send,selector:"button[aria-label=Send]"}), {ok:true});
  assert.equal(await page.evaluate(() => window.sent), 1);
  const response = {kind:"answer-box",snapshot:true,selector:"[data-chatgpt-assistant-response] [data-response-body]"};
  await page.evaluate(() => document.body.insertAdjacentHTML("beforeend",
    '<section data-talvt-turn-state="complete"><div data-chatgpt-assistant-response><p data-response-body>Old</p></div></section>' +
    '<section id="latest" data-talvt-turn-state="thinking"><p data-accepted-prompt-id>New question</p></section>'));
  const pending = await run(command,response);
  assert.ok(pending.waitingForBody && pending.accepted && pending.busy);
  assert.equal(pending.answer,"");
  await page.locator("#latest").evaluate(el => {
    el.dataset.talvtTurnState = "in_progress";
    el.insertAdjacentHTML("beforeend",
      '<div data-turn-activity-window><div data-live-response-surface>Thinking</div></div>' +
      '<div data-turn-response data-local-conversation-final-assistant><div data-chatgpt-assistant-response>' +
      '<h4>Assistant</h4><div hidden data-dil-response data-d-streaming-reveal>Hidden</div>' +
      '<div id="prose" data-dil-response data-d-streaming-reveal>Ne</div></div></div>');
  });
  assert.deepEqual(await run(command,response),{ok:true,answer:"Ne",count:2,busy:true,provisional:true});
  await page.locator("#prose").evaluate(el => el.textContent += "w");
  assert.equal((await run(command,response)).answer,"New");
  await page.locator("#prose").evaluate(el => el.setAttribute("aria-hidden","true"));
  assert.ok((await run(command,response)).waitingForBody);
  await page.locator("#prose").evaluate(el => { el.removeAttribute("aria-hidden"); el.textContent = "Stale"; });
  await page.locator("#latest").evaluate(el => el.insertAdjacentHTML("beforeend",
    '<div data-chatgpt-assistant-response><p data-response-body>New</p></div>'));
  assert.equal((await run(command,response)).busy,true);
  await page.locator("#latest").evaluate(el => el.dataset.talvtTurnState = "complete");
  const done = await run(command,response);
  assert.equal(done.answer,"New");
  assert.equal(done.busy,false);
  await page.evaluate(() => document.body.append(document.querySelector("form").cloneNode(true)));
  assert.equal(await run(clean, input), "ambiguous");
  assert.deepEqual(await run(command, {...input,check:true}), {error:"ambiguous_selector"});
  await page.close();
}

async function inspectChatVariants(browser) {
  const script = fs.readFileSync(path.resolve(__dirname, "../server/chat_learning.js"), "utf8");
  const command = execFileSync("python", ["-c", "from site_browser_actions import COMMAND; print(COMMAND)"],
    {cwd:path.resolve(__dirname,"../server"),encoding:"utf8"});
  const url = "https://example.test/variants";
  for (const variant of ["nested", "stream", "generic", "ambiguous"]) {
    const page = await browser.newPage();
    await page.route(url, route => route.fulfill({contentType:"text/html", body:
      '<aside><textarea></textarea><button>Send</button></aside>' +
      '<main role="log"><article><div data-role="assistant">Old</div></article></main>' +
      '<footer><div contenteditable="true" class="ProseMirror"></div>' +
      '<button aria-label="Upload">+</button><button class="launch"><span>↑</span></button></footer>'
    }));
    await page.goto(url);
    await page.evaluate(variant => {
      const log = document.querySelector("main");
      const button = document.querySelector(".launch");
      if (variant === "stream") button.title = "ارسال";
      function submit() {
        log.insertAdjacentHTML("beforeend", '<article data-role="user"><div class="markdown">Prompt</div></article>');
        if (variant === "nested" || variant === "ambiguous") {
          log.insertAdjacentHTML("beforeend", '<article><div data-role="assistant">New</div></article>');
          if (variant === "ambiguous") log.insertAdjacentHTML("beforeend", '<article><div data-role="assistant">Other</div></article>');
          return;
        }
        button.hidden = true;
        setTimeout(() => { button.hidden = false; }, 1100);
        const turn = document.createElement("article");
        turn.className = variant === "stream" ? "ds-markdown" : "message";
        turn.textContent = "N";
        log.append(turn);
        setTimeout(() => { turn.textContent = "New"; }, 120);
      }
      button.onclick = submit;
      document.querySelector("footer div").onkeydown = event => {
        if (event.key === "Enter") { event.preventDefault(); submit(); }
      };
    }, variant);
    await page.evaluate(`void (globalThis.lesson = (${script})(${JSON.stringify({url,key:"stopLearning"})}))`);
    await page.locator("footer div").pressSequentially("Prompt");
    if (variant === "stream") await page.locator("footer div").press("Enter");
    else await page.locator(".launch span").click();
    if (variant === "ambiguous") {
      await page.waitForTimeout(1000);
      assert.equal(await page.evaluate(() => typeof globalThis.stopLearning), "function");
      await page.evaluate(() => globalThis.stopLearning());
    } else {
      await page.waitForFunction(() => !globalThis.stopLearning, null, {timeout:5000});
      const {selectors} = await page.evaluate(() => globalThis.lesson);
      await page.locator(selectors["send-button"]).waitFor({state:"visible",timeout:3000});
      assert.equal(await page.locator(selectors["send-button"]).getAttribute("class"), "launch");
      assert.equal(await page.locator(selectors["input-box"]).getAttribute("class"), "ProseMirror");
      assert.equal(await page.locator(selectors["answer-box"]).textContent(), "New");
      await page.evaluate(() => {
        const log = document.querySelector("main");
        const next = log.lastElementChild.cloneNode(true);
        (next.firstElementChild || next).textContent = "Next";
        log.append(next);
      });
      const read = {url, kind:"answer-box", selector:selectors["answer-box"], snapshot:true};
      assert.equal((await page.evaluate(`(${command})(${JSON.stringify(read)})`)).answer, "Next");
    }
    await page.close();
  }
}

async function inspectChatLearning(browser) {
  const script = execFileSync("python", ["-c", "from site_action_learning import LEARN; print(LEARN)"], {
    cwd: path.resolve(__dirname, "../server"), encoding: "utf8",
  });
  const page = await browser.newPage();
  const url = "https://example.test/learn";
  await page.route(url, route => route.fulfill({contentType:"text/html", body:
    '<div id="chat"><div data-role="assistant">Previous answer</div></div>' +
    '<form><textarea data-testid="composer-input"></textarea><button type="submit">Send</button></form>'
  }));
  await page.goto(url);
  await page.evaluate(() => {
    document.querySelector("form").onsubmit = event => {
      event.preventDefault();
      history.pushState({}, "", "/learn/new-conversation");
      const answer = document.createElement("div");
      answer.dataset.role = "assistant";
      answer.textContent = "Private answer";
      document.querySelector("#chat").append(answer);
    };
  });
  await page.evaluate(`void (globalThis.lesson = (${script})(${JSON.stringify({url, key:"learningStop"})}))`);
  await page.locator("textarea").pressSequentially("Private prompt");
  await page.getByRole("button", {name:"Send"}).click();
  const result = await page.evaluate(() => globalThis.lesson);
  assert.equal(new URL(page.url()).pathname, "/learn/new-conversation");
  assert.deepEqual(Object.keys(result.selectors).sort(), ["answer-box", "input-box", "send-button"]);
  assert.ok(!JSON.stringify(result).includes("Private"));
  assert.equal(await page.locator(result.selectors["answer-box"]).count(), 1);
  assert.equal(await page.locator(result.selectors["answer-box"]).textContent(), "Private answer");
  assert.equal(await page.evaluate(() => Boolean(globalThis.learningStop)), false);

  await page.evaluate(`void (globalThis.lesson = (${script})(${JSON.stringify({url, key:"learningStop"})}))`);
  await page.evaluate(() => globalThis.learningStop());
  assert.deepEqual(await page.evaluate(() => globalThis.lesson), {selectors:{}});
  await page.close();
}

async function inspect(browser, width, reducedMotion) {
  const page = await browser.newPage({viewport:{width,height:width < 500 ? 480 : 820},reducedMotion});
  const sites = ["https://example.net/"];
  const actions = new Map();
  let logReads = 0;
  const menus = {models:[], thinking:[]};
  const rules = new Map(), detectors = new Map();
  const system = [
    {code:"no_reply",label:"No reply",allowed:["report","reload"]},
    {code:"site_unavailable",label:"Site unavailable",allowed:["report","reload"]},
    {code:"device_offline",label:"Device offline",allowed:["report"]},
  ];
  let panelPrefs, previewSocket;
  await page.routeWebSocket("**/devices/ws", ws => ws.onMessage(raw => {
    const {action, url, kind, selector, selectors, proofs} = JSON.parse(raw);
    if (action.startsWith("api-")) {
      if (action === "api-playground") {
        assert.equal(JSON.parse(raw).effort,"high");
        const input = JSON.parse(raw).messages.at(-1).content;
        if (input === "Preview") {
          assert.equal(JSON.parse(raw).replace_preview,true);
          previewSocket = ws;
          ws.send(JSON.stringify({progress:"Re"}));
          return ws.send(JSON.stringify({progress:"ply"}));
        }
        return ws.send(JSON.stringify({answer:"Reply to " + input}));
      }
      const settings = panelPrefs ??= {global_keys:true,playground:true,memory:true,structured:true,repair:true,live:true,
        idle_page:false,keep_alive:true,idle_count:1,keep_seconds:900};
      if (action === "api-settings") settings[JSON.parse(raw).name] = JSON.parse(raw).value ?? JSON.parse(raw).enabled;
      const site = {id:"laptop-id", name:"Laptop", url:"https://example.net/", levels:["high"], models:{"sample-default":"Default"}};
      const keys = action === "api-create" ? [{name:JSON.parse(raw).name,device_id:site.id,url:site.url,id:"fixture",created:now}] : [];
      return ws.send(JSON.stringify({settings,sites:[site],keys,key:keys.length ? "test-key-only" : undefined}));
    }
    if (action === "site-logs") {
      logReads++;
      return ws.send(JSON.stringify({logs:Array.from({length:50}, (_,i) => ({
        time:now, kind:"thinking", event:"choice-record", outcome:"menu_timeout", trace_id:logReads + "-" + i,
      }))}));
    }
    if (action.startsWith("choice-")) {
      const data = JSON.parse(raw);
      if (action === "choice-save") menus[kind].push(...data.items);
      if (action === "choice-delete") menus[kind] = menus[kind].filter(item => item.name !== data.name);
      if (action === "choice-record") return ws.send(JSON.stringify({items:[{name:"Fast",steps:[["#fast"]]}]}));
      return ws.send(JSON.stringify({items:menus[kind]}));
    }
    if (action.startsWith("rule-") || action.startsWith("error-")) {
      const {code, reaction, previous} = JSON.parse(raw);
      if (action === "error-save") {
        detectors.delete(previous);
        detectors.set(code, {code, selector});
      }
      if (action === "error-delete") detectors.delete(code);
      if (action === "rule-test") return ws.send(JSON.stringify({visible:true}));
      if (action === "rule-system-save") rules.set(code, {code, reaction, system:true});
      if (action === "rule-order") {
        const sorted = JSON.parse(raw).order.map(key => rules.get(key.split(":")[1]));
        rules.clear();
        sorted.forEach(rule => rules.set(rule.code, rule));
      }
      if (action === "rule-save") rules.set(code, {code, reaction, selector});
      if (action === "rule-delete") rules.delete(code);
      return ws.send(JSON.stringify({system, rules:[...rules.values()], errors:[...detectors.values()]}));
    }
    if (action === "site-flow-get") return ws.send(JSON.stringify(actions.get(url) ?? {verified:false, selectors:{}}));
    if (action === "site-flow-learn") {
      const selectors = {"input-box":"#learned-input", "send-button":"#learned-send", "answer-box":"#learned-answer"};
      actions.set(url, {verified:false, selectors});
      ws.send(JSON.stringify({progress:"auto_detect_ready"}));
      return void setTimeout(() => ws.send(JSON.stringify({
        saved:true, verified:false, selectors,
        proofs: {"input-box":"input-box", "send-button":"send-button", "answer-box":"answer-box"}
      })), 600);
    }
    if (action === "site-action-check") return ws.send(JSON.stringify(
      selector.startsWith("#") ? {ok:true, proof:kind} : {error:"element_missing"}));
    if (action === "site-flow-verify") {
      assert.equal(Object.keys(proofs).length, 3);
      actions.set(url, {verified:true, selectors});
      return ws.send(JSON.stringify({verified:true}));
    }
    if (action === "site-save") sites.push(url);
    ws.send(JSON.stringify(action === "site-test" ? {opened:true} : {sites}));
  }));
  await page.route("https://example.org/favicon.ico?size=32", route =>
    route.fulfill({path:path.join(root, "assets/spoon2.png"), contentType:"image/png"}));
  const errors = [];
  page.on("pageerror",error=>errors.push(error.message));
  await page.addInitScript(() => {
    window.spoonFrames = [];
    const animate = Element.prototype.animate;
    Element.prototype.animate = function(frames, options) {
      if (this.matches("#devices, #device-detail, #site-editor, #site-settings, .device-open")) {
        window.spoonFrames.push({ id: this.id || "device-open", frames, duration: options.duration });
      }
      return animate.call(this, frames, options);
    };
  });
  await page.goto("http://127.0.0.1:"+server.address().port+"/spoon2/panel/");
  await page.getByRole("heading",{name:"Home",exact:true}).waitFor();
  const dock = page.getByRole("navigation", {name:"Main navigation"});
  assert.equal(await page.locator("#home a").count(), 4);
  assert.equal(await dock.locator("[aria-current]").getAttribute("href"), "#home");
  await page.locator("#home a[href='#settings']").click();
  const count = page.getByRole("spinbutton",{name:"Pages per site"});
  const seconds = page.getByRole("spinbutton",{name:"Seconds after reply"});
  await page.waitForFunction(() => document.querySelector('[name=idle_count]')?.disabled);
  assert.ok(await count.isDisabled());
  await page.getByRole("switch",{name:"Idle Page"}).click();
  await page.waitForFunction(() => !document.querySelector('[name=idle_count]').disabled);
  await count.fill("2");
  await count.press("Enter");
  await page.waitForFunction(() => !document.querySelector("#settings [data-options]").inert);
  assert.equal(panelPrefs.idle_count,2);
  await seconds.fill("45");
  await seconds.press("Enter");
  await page.waitForFunction(() => !document.querySelector("#settings [data-options]").inert);
  assert.equal(panelPrefs.keep_seconds,45);
  await page.getByRole("switch",{name:"Keep Alive Page"}).click();
  await page.waitForFunction(() => document.querySelector('[name=keep_seconds]').disabled);
  assert.equal(await count.inputValue(),"2");
  assert.ok(await page.locator("#settings").evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  await page.getByRole("switch",{name:"JSON replies"}).click();
  await page.getByText("Saved",{exact:true}).waitFor();
  assert.ok(await page.getByRole("switch",{name:"Automatic correction"}).isDisabled());
  await dock.getByRole("link",{name:"Playground"}).click();
  const composer = page.locator("#playground textarea");
  await page.locator("#playground [name=effort]").selectOption("high");
  await composer.fill("Preview");
  await composer.press("Enter");
  const liveReply = page.locator("[data-chat] .streaming .assistant");
  await liveReply.filter({hasText:/^Reply$/}).waitFor();
  previewSocket.send(JSON.stringify({progress:{replace:"Updated preview"}}));
  await liveReply.filter({hasText:/^Updated preview$/}).waitFor();
  await page.locator("#playground textarea").fill("Second");
  await page.locator("#playground [type=submit]").click();
  await page.getByText("Reply to Second").waitFor();
  previewSocket.send(JSON.stringify({answer:"Reply to Preview"}));
  await page.getByText("Reply to Preview").waitFor();
  assert.deepEqual(await page.locator("[data-chat] .assistant").allTextContents(), ["Reply to Preview","Reply to Second"]);
  assert.equal(await page.locator("[data-chat] .done button").count(),2);
  assert.ok(await page.locator("#playground").evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  await page.locator("#playground [data-reset]").click();
  assert.equal(await page.locator("[data-chat] article").count(),0);
  await composer.fill("سلام");
  await composer.press("Shift+Enter");
  assert.equal(await composer.inputValue(),"سلام\n");
  await dock.getByRole("link",{name:"API"}).click();
  await page.locator("#api-endpoint").waitFor();
  const api = page.locator("#api");
  await api.locator("[data-key-name]").fill("Desktop key");
  await api.locator("[data-create]").click();
  await api.getByText("Desktop key",{exact:true}).waitFor();
  await api.getByText("test-key-only",{exact:true}).waitFor();
  await api.locator("[data-hide]").click();
  assert.equal(await api.locator("[data-secret] pre").textContent(),"");
  await api.getByRole("button",{name:"Revoke",exact:true}).click();
  await api.getByRole("button",{name:"Confirm revoke"}).click();
  await api.getByText("Key revoked.").waitFor();
  await page.goBack();
  await page.locator("#playground").waitFor();
  await dock.getByRole("link",{name:"Devices"}).click();
  await page.getByRole("heading",{name:"Devices",exact:true}).waitFor();
  await page.waitForFunction(() => document.getAnimations().length === 0);
  const first = page.getByRole("button",{name:/laptop/});
  await first.waitFor();
  if (width >= 1000) {
    const dimensions = await page.evaluate(() => ({
      panel: document.querySelector(".devices-panel").getBoundingClientRect().width,
      button: document.querySelector("#add-device").getBoundingClientRect().height,
      rem: parseFloat(getComputedStyle(document.documentElement).fontSize),
    }));
    assert.ok(dimensions.panel >= 57 * dimensions.rem, "The Devices roster uses the wider frame.");
    assert.ok(dimensions.button >= 2.75 * dimensions.rem && dimensions.button < 3 * dimensions.rem,
              "The roster actions are compact while keeping a 44px target.");
  }
  await page.waitForFunction(() => document.querySelector(".brand-mark").naturalWidth > 0);
  assert.equal(await page.locator('link[rel="icon"]').getAttribute("href"),
               await page.locator(".brand-mark").getAttribute("src"));
  assert.equal(await page.evaluate(() => {
    const list = document.querySelector("#devices");
    list.scrollTop = 90;
    const scrolled = list.scrollTop > 0 && getComputedStyle(list).scrollbarWidth === "none";
    list.scrollTop = 0;
    window.scrollTo(0, 100);
    return scrolled && window.scrollY === 0;
  }), true, "Only the long Devices list scrolls, with no scrollbar.");
  assert.equal(await page.getByRole("button",{name:"Delete",exact:true}).isVisible(),false);
  await first.press("Enter");
  if (reducedMotion !== "reduce") {
    await page.waitForFunction(() => window.spoonFrames.some(a =>
      a.id === "device-detail" && a.frames[0].opacity === 0 && a.frames[1].opacity === 1));
  }
  await page.getByRole("heading",{name:"laptop",exact:true}).waitFor();
  assert.equal(await page.locator("#devices").isVisible(),false);
  const add = page.getByRole("button", {name:"Add site"});
  await add.waitFor();
  await page.getByRole("button", {name:"Settings for example.net"}).click();
  await page.getByRole("region", {name:"Site settings"}).waitFor();
  const trail = page.getByRole("navigation", {name:"Breadcrumb"});
  assert.equal(await trail.locator("[aria-current=page]").textContent(), "example.net");
  await trail.getByRole("button", {name:"laptop"}).click();
  await add.waitFor();
  await page.getByRole("button", {name:"Settings for example.net"}).click();
  await trail.getByRole("button", {name:"Devices"}).click();
  await first.waitFor();
  await first.click();
  await add.waitFor();
  await page.getByRole("button", {name:"Settings for example.net"}).click();
  await page.locator("#site-settings-back").click();
  await add.waitFor();
  assert.equal(await page.locator(".device-boxes li").count(),2);
  await page.waitForFunction(() => document.getAnimations().length === 0);
  assert.ok(await add.evaluate(el => el.getBoundingClientRect().left > innerWidth / 2));
  for(const name of ["Back","Delete","Show connection key"]) {
    assert.equal(await page.getByRole("button",{name:new RegExp(name),exact:false}).first().isVisible(),true);
  }
  assert.equal(await page.locator("#lock").isVisible(),false);
  await page.waitForFunction(() => document.getAnimations().length === 0);
  const gap = await page.evaluate(() => {
    const header = document.querySelector(".page-header").getBoundingClientRect();
    const detail = document.querySelector("#device-detail").getBoundingClientRect();
    return detail.top - header.bottom;
  });
  if (width >= 500) assert.ok(gap >= 18, "The detail card has visible separation from its header.");
  await add.click();
  await page.locator("#site-url").fill("example.org");
  await page.waitForFunction(() => document.getAnimations().length === 0);
  assert.ok(await page.locator("#site-editor").evaluate(el =>
    el.offsetTop >= 0 && el.getBoundingClientRect().top -
      document.querySelector(".page-header").getBoundingClientRect().bottom >= 19));
  await page.locator("#site-back").click();
  await add.waitFor();
  assert.deepEqual(sites, ["https://example.net/"]);
  await add.click();
  await page.locator("#site-url").fill("example.org");
  await page.locator("#site-test").click();
  await page.waitForFunction(() => document.querySelector("#site-preview img")?.naturalWidth > 0);
  await page.locator("#site-save").click();
  await add.waitFor();
  assert.deepEqual(sites, ["https://example.net/", "https://example.org/"]);
  await page.waitForFunction(() => document.getAnimations().length === 0);
  const site = page.getByRole("button", {name:"Settings for example.org"});
  assert.ok(await site.evaluate((el, mobile) => {
    const saved = el.getBoundingClientRect(), plus = document.querySelector(".site-add").getBoundingClientRect();
    return mobile ? saved.top > plus.bottom : saved.right < plus.left;
  }, width < 500));
  await site.click({ position: {x: 10, y: 10} });
  await page.getByRole("region", {name:"Site settings"}).waitFor();
  assert.equal(await page.locator("[data-settings-url]").textContent(), "https://example.org/");
  assert.equal(await page.locator(".site-action-slots .card").count(), 4);
  assert.equal(await page.locator("#site-settings [data-action-autostart]").count(), 0);
  await page.waitForFunction(() => document.getAnimations().length === 0);
  const measure = () => page.locator(".site-action-slots").evaluate(grid => {
    const cards = [...grid.children];
    const [first, second] = cards;
    const logs = grid.parentElement.querySelector("[data-logs]").getBoundingClientRect();
    const bounds = grid.getBoundingClientRect();
    const result = {
      square: cards.every(el => Math.abs(el.offsetWidth - el.offsetHeight) <= 1),
      firstRow: cards.filter(el => el.offsetTop === second.offsetTop).length,
      fits: cards.every(el => el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1),
    };
    const last = cards.at(-1).getBoundingClientRect();
    result.fits &&= logs.bottom <= bounds.top && Math.abs(logs.right - bounds.right) < 1;
    result.fits &&= Math.abs(last.right - bounds.right) < 1;
    result.fits &&= cards.every(card => {
      const box = card.getBoundingClientRect();
      return [...card.children].every(child => {
        const rect = child.getBoundingClientRect();
        return Math.abs(rect.left + rect.width / 2 - box.left - box.width / 2) < 1;
      });
    });
    result.fits &&= Math.abs(last.width - first.getBoundingClientRect().width) < 1;
    return result;
  });
  assert.deepEqual(await measure(), {square:true, firstRow:width < 500 ? 2 : 4, fits:true});
  if (width > 1000) {
    const original = page.viewportSize();
    for (const viewport of [{width:1987, height:975}, {width:994, height:488}, {width:665, height:720}]) {
      await page.setViewportSize(viewport);
      assert.deepEqual(await measure(), {square:true, firstRow:4, fits:true});
    }
    await page.setViewportSize(original);
  }
  const history = page.locator("#site-logs");
  await page.locator("[data-logs]").click();
  await history.getByText("1-0",{exact:true}).waitFor();
  assert.equal(await history.locator("li").count(), 50);
  await history.locator("[data-refresh]").click();
  await history.getByText("2-0",{exact:true}).waitFor();
  await history.locator("[data-close]").click();
  const defaults = page.locator("#site-rules");
  const editor = page.locator("#rule-editor");
  const addRule = page.getByRole("button", {name:"Add site rule"});
  await addRule.click();
  assert.equal(await defaults.locator("li").count(), 0);
  await editor.getByLabel("Detected error").selectOption("device_offline");
  assert.deepEqual(await editor.locator('select[name=reaction] option').evaluateAll(
    options => options.map(option => option.value)), ["report"]);
  await editor.getByRole("button", {name:"Save rule"}).click();
  await defaults.getByText("Device offline").waitFor();
  await addRule.click();
  await editor.getByLabel("When detected").selectOption("reload");
  await editor.getByRole("button", {name:"Save rule"}).click();
  await defaults.getByText("Reload page").waitFor();
  const grips = defaults.locator(".grip");
  if (width > 800) {
    await grips.last().dragTo(grips.first());
  } else {
    await grips.last().press("ArrowUp");
  }
  await defaults.locator("li").first().getByText("No reply").waitFor();
  await page.waitForFunction(() => !document.querySelector("[data-rule-add]").disabled);
  assert.equal([...rules.keys()][0], "no_reply");
  for (const label of ["No reply", "Device offline"]) {
    await defaults.getByText(label).click();
    await editor.getByRole("button", {name:"Delete", exact:true}).click();
    await editor.getByRole("button", {name:"Confirm delete"}).click();
    await editor.waitFor({state:"hidden"});
  }
  await page.getByRole("button", {name:/Error handler/}).click();
  const handler = page.locator("#error-editor");
  await handler.getByRole("button", {name:"Add error"}).click();
  await handler.getByLabel("Error name").fill("E_42");
  await handler.getByLabel("CSS selector").fill(".warning");
  await handler.getByRole("button", {name:"Test"}).click();
  await handler.getByText("Visible match found.").waitFor();
  await handler.getByRole("button", {name:"Save error"}).click();
  await handler.getByRole("button", {name:/E_42/}).click();
  await handler.getByLabel("Error name").fill("Network error");
  await handler.getByRole("button", {name:"Save error"}).click();
  await handler.getByRole("button", {name:/Network error/}).waitFor();
  await handler.getByRole("button", {name:"Close",exact:true}).click();
  assert.equal(await page.locator("#site-rules li").count(), 0);
  await addRule.click();
  assert.equal(await editor.getByLabel("Detected error").inputValue(), "Network error");
  assert.equal(await editor.locator("[name=selector]").count(), 0);
  await editor.getByLabel("When visible").selectOption("sign_out");
  assert.equal(await editor.getByRole("checkbox").isVisible(), true);
  assert.equal(await editor.locator("form").evaluate(form => form.checkValidity()), false);
  await editor.getByRole("checkbox").check();
  assert.equal(await editor.locator("form").evaluate(form => form.checkValidity()), true);
  await editor.getByLabel("When visible").selectOption("reload");
  await editor.getByRole("button", {name:"Save rule"}).click();
  await page.locator("#site-rules .card").click();
  assert.equal(await editor.getByLabel("When visible").inputValue(), "reload");
  await editor.getByRole("button", {name:"Delete", exact:true}).click();
  await editor.getByRole("button", {name:"Confirm delete"}).click();
  await editor.waitFor({state:"hidden"});
  assert.equal(await page.locator("#site-rules li").count(), 0);
  assert.equal(await addRule.isEnabled(), true);
  await page.getByRole("button", {name:/Error handler/}).click();
  await handler.getByRole("button", {name:/Network error/}).click();
  await handler.getByRole("button", {name:"Delete",exact:true}).click();
  await handler.getByRole("button", {name:"Confirm delete"}).click();
  await handler.getByText(/No errors yet/).waitFor();
  await handler.getByRole("button", {name:"Close",exact:true}).click();
  await addRule.click();
  assert.deepEqual(await editor.locator("[name=code] option").evaluateAll(
    options => options.map(option => option.value)), ["no_reply", "site_unavailable", "device_offline"]);
  await editor.locator("[data-close-editor]").click();
  const choices = page.locator("#choice-editor");
  for (const kind of ["models","thinking"]) {
    await page.locator(`[data-choices=${kind}]`).click();
    await choices.getByText("Default",{exact:true}).waitFor();
    assert.equal(await choices.locator("[data-library] ul > li").count(), 0);
    if (kind === "models") {
      await choices.locator("[data-add]").click();
      await choices.getByLabel("Name",{exact:true}).fill("Pro");
      await choices.locator("textarea").fill("alert(1)");
      await choices.locator("[data-test]").click();
      await choices.getByText(/Use click/).waitFor();
      await choices.locator(".notice-close").click();
      await choices.locator("textarea").fill('click("#pro");');
      await choices.getByRole("button",{name:"Save",exact:true}).click();
      await choices.getByText("Pro",{exact:true}).waitFor();
    } else {
      await choices.locator("[data-record]").click();
      await choices.locator("[data-import]").click();
      await choices.locator("[data-efforts] select").first().selectOption("Fast");
      await choices.locator("[data-library] ul").getByText("Fast",{exact:true}).click();
      await choices.locator("[data-delete]").click();
      await choices.locator("[data-delete]").click();
      await choices.locator("[data-library]").waitFor();
    }
    await choices.locator("[data-exit]").click();
  }
  await page.waitForFunction(() => document.getAnimations().length === 0);
  const dialog = page.locator("#site-action-editor");
  const tile = page.getByRole("button", {name:/Chat action/});
  await tile.click();
  const final = dialog.getByRole("button", {name:"Run final test"});
  assert.equal(await final.isDisabled(), true);
  await dialog.getByRole("button", {name:"Action help"}).click();
  await dialog.getByText(/Auto Detect opens the saved site and sends one numeric challenge/).waitFor();
  await dialog.getByRole("button", {name:"Action help"}).click();
  for (const [label, selector] of [["Input box", "#input"], ["Send button", "#send"], ["Answer box", "#answer"]]) {
    const field = dialog.getByLabel(label, {exact:true});
    await field.fill(selector);
    await dialog.getByRole("button", {name:`Test ${label}`}).click();
    await field.locator("../..").getByText("Passed", {exact:true}).waitFor();
    assert.equal(await final.isDisabled(), label !== "Answer box");
  }
  await dialog.getByLabel("Answer box", {exact:true}).fill("#latest");
  assert.equal(await final.isDisabled(), true);
  await dialog.getByRole("button", {name:"Test Answer box"}).click();
  await final.click();
  await dialog.getByText("Final test passed. Chat action verified and saved.", {exact:true}).waitFor();
  await dialog.getByRole("button", {name:"Close"}).click();
  assert.equal(await tile.getAttribute("data-verified"), "");
  await tile.click();
  assert.equal(await dialog.getByLabel("Answer box", {exact:true}).inputValue(), "#latest");
  await dialog.getByRole("button", {name:"Close"}).click();
  await dialog.waitFor({state:"hidden"});
  assert.equal(await page.getByRole("button", {name:"Auto Detect", exact:true}).count(), 0);
  await tile.click();
  await dialog.getByRole("button", {name:"Auto Detect", exact:true}).click();
  await dialog.getByText(/Finding the editor and Send button/).waitFor();
  await dialog.getByText("Selectors detected and saved. Ready for the final test.").waitFor();
  assert.equal(await dialog.getByLabel("Answer box", {exact:true}).inputValue(), "#learned-answer");
  assert.equal(await final.isDisabled(), false);
  assert.equal(await tile.getAttribute("data-verified"), null);
  await dialog.getByRole("button", {name:"Close"}).click();
  await page.locator("#site-settings-back").click();
  await site.waitFor();
  await page.waitForFunction(() => document.getAnimations().length === 0);
  assert.ok(await site.evaluate(el => el === document.activeElement));
  if (width < 500) {
    assert.equal(await page.evaluate(() => {
      const area = document.querySelector(".device-boxes");
      const heading = document.querySelector(".page-header");
      const fixed = heading.getBoundingClientRect().top;
      for (let i=0;i<24;i++) {
        const card = document.createElement("li");
        card.append(document.createElement("button"));
        area.append(card);
      }
      area.scrollTop = 80;
      return area.scrollTop > 0 && scrollY === 0 &&
        heading.getBoundingClientRect().top === fixed && getComputedStyle(area).scrollbarWidth === "none";
    }), true, "On a short screen the detail workspace scrolls independently.");
  }
  await page.getByRole("button",{name:"Delete",exact:true}).click();
  await page.getByRole("dialog",{name:"Delete device"}).waitFor();
  await page.getByRole("button",{name:"Cancel",exact:true}).click();
  await page.getByRole("button",{name:"Back"}).click();
  await page.getByRole("heading",{name:"Devices",exact:true}).waitFor();
  await page.waitForFunction(() => document.getAnimations().length === 0);
  assert.equal(await first.evaluate(el=>el===document.activeElement),true);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),true);
  const frames = await page.evaluate(() => window.spoonFrames);
  if (reducedMotion === "reduce") {
    assert.equal(frames.length, 0);
  } else {
    for (const id of ["site-editor", "site-settings", "devices", "device-detail"]) {
      assert.ok(frames.some(a => a.id === id && a.duration === 285 &&
        a.frames[0].transform?.includes("scale(") && a.frames[0].opacity === 0 &&
        a.frames[1].transform === "none" && a.frames[1].opacity === 1), id);
    }
    assert.ok(frames.some(a => a.id === "device-open" && a.frames[0].transform?.includes("scale(")));
  }
  assert.deepEqual(errors,[]);
  await page.close();
}
async function inspectPanelTransition(browser, width) {
  panelUnlocked = false;
  const page = await browser.newPage({ viewport: { width, height: 800 }, reducedMotion: "no-preference" });
  await page.addInitScript(() => {
    window.sessionMotion = [];
    const animate = Element.prototype.animate;
    Element.prototype.animate = function(frames, options) {
      if (this.matches("#unlock, #home, #devices")) window.sessionMotion.push([this.id, frames]);
      return animate.call(this, frames, options);
    };
  });
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  const settled = () => page.waitForFunction(() => document.getAnimations().length === 0);
  const panelWidth = () => page.locator(".page-panel").evaluate(el => el.getBoundingClientRect().width);
  await page.goto("http://127.0.0.1:" + server.address().port + "/spoon2/panel/");
  await page.getByLabel("Panel password").fill("fixture-password");
  assert.equal(await page.locator("#dock").isVisible(),false);
  const loginWidth = await panelWidth();
  await page.getByRole("button", { name: "Unlock" }).click();
  await page.getByRole("button", { name: "Lock panel" }).waitFor();
  await settled();
  assert.equal(await panelWidth(), loginWidth);
  await page.locator("#home a[href='#devices']").click();
  await page.locator("#devices").waitFor();
  await settled();
  await page.getByRole("button", { name: /laptop/ }).click();
  await page.getByRole("heading", { name: "laptop", exact: true }).waitFor();
  await settled();
  assert.equal(await panelWidth(), loginWidth);
  await page.getByRole("button", { name: "Back" }).click();
  await page.getByRole("button", { name: "Lock panel" }).waitFor();
  await settled();
  await page.getByRole("button", { name: "Lock panel" }).click();
  await page.getByLabel("Panel password").waitFor();
  await settled();
  assert.equal(await panelWidth(), loginWidth);
  const animations = await page.evaluate(() => window.sessionMotion);
  assert.ok(animations.some(([id, frames]) => id === "home" && frames[0].opacity < frames[1].opacity));
  assert.ok(animations.some(([id, frames]) => id === "unlock" && frames[0].opacity < frames[1].opacity));
  assert.ok(animations.some(([id, frames]) => id === "devices" && frames[0].opacity < frames[1].opacity));
  assert.deepEqual(errors, []);
  await page.close();
}

(async()=>{
  await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
  let browser;
  try {
    browser = await chromium.launch({executablePath:process.argv[2],headless:true,args:["--no-sandbox"]});
    await inspectFastpassProject(browser);
    await inspectMenus(browser);
    await inspectRules(browser);
    await inspectIdleGuard(browser);
    await inspectBrowserActions(browser);
    await inspectChatLearning(browser);
    await inspectChatVariants(browser);
    await inspect(browser,1250,"no-preference");
    await inspect(browser,390,"reduce");
    await inspectPanelTransition(browser, 1250);
    await inspectPanelTransition(browser, 390);
    console.log("PASS: device details and animation, fixed shell, equal page widths, animated login and lock");
  } finally { if(browser) await browser.close(); server.close(); }
})().catch(err=>{ console.error(err); process.exitCode=1; });
