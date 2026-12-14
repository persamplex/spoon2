const http = require("node:http");
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");
const root = path.resolve(__dirname, "../server/web");
const prefix = "/spoon2/panel/";
const now = new Date().toISOString();
const devices = [{id:"laptop-id", name:"laptop", kind:"windows_bridge", registered:true, online:true, last_seen:now},
                 {id:"test-id", name:"test", kind:"windows_bridge", registered:true, online:false}];
const mime = {js:"text/javascript",css:"text/css",html:"text/html"};
const server = http.createServer((req,res)=>{
  if(req.url === "/spoon2/api/devices") {
    res.setHeader("Content-Type","application/json");
    res.end(JSON.stringify({devices}));
    return;
  }
  const relative = req.url.startsWith(prefix) ? req.url.slice(prefix.length) || "index.html" : "";
  const asset = path.resolve(root, relative);
  const type = mime[path.extname(asset).slice(1)];
  if (!asset.startsWith(root + path.sep) || !type || !fs.existsSync(asset)) {
    res.writeHead(404);
    res.end();
    return;
  }
  res.setHeader("Content-Type", type);
  res.end(fs.readFileSync(asset));
});
async function inspect(browser, width, reducedMotion) {
  const page = await browser.newPage({viewport:{width,height:820},reducedMotion});
  const errors = [];
  page.on("pageerror",error=>errors.push(error.message));
  await page.addInitScript(() => {
    window.spoonTransitionCount = 0;
    const start = document.startViewTransition.bind(document);
    document.startViewTransition = (...args) => { window.spoonTransitionCount++; return start(...args); };
  });
  await page.goto("http://127.0.0.1:"+server.address().port+"/spoon2/panel/");
  await page.getByRole("heading",{name:"Devices",exact:true}).waitFor();
  const first = page.getByRole("button",{name:/laptop/});
  await first.waitFor();
  assert.equal(await page.getByRole("button",{name:"Delete",exact:true}).isVisible(),false);
  await first.press("Enter");
  await page.getByRole("heading",{name:"laptop",exact:true}).waitFor();
  assert.equal(await page.locator("#devices").isVisible(),false);
  assert.equal(await page.locator(".device-boxes li").count(),12);
  for(const name of ["Back","Delete","Show connection key"]) {
    assert.equal(await page.getByRole("button",{name:new RegExp(name),exact:false}).first().isVisible(),true);
  }
  assert.equal(await page.locator("#lock").isVisible(),false);
  await page.getByRole("button",{name:"Delete",exact:true}).click();
  await page.getByRole("dialog",{name:"Delete device"}).waitFor();
  await page.getByRole("button",{name:"Cancel",exact:true}).click();
  await page.getByRole("button",{name:"Back"}).click();
  await page.getByRole("heading",{name:"Devices",exact:true}).waitFor();
  await page.waitForFunction(()=>!document.documentElement.classList.contains("spoon-view-motion"));
  assert.equal(await first.evaluate(el=>el===document.activeElement),true);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),true);
  assert.equal(await page.evaluate(()=>window.spoonTransitionCount),reducedMotion==="reduce"?0:2);
  assert.deepEqual(errors,[]);
  await page.close();
}
(async()=>{
  await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
  let browser;
  try {
    browser = await chromium.launch({executablePath:process.argv[2],headless:true,args:["--no-sandbox"]});
    await inspect(browser,1250,"no-preference");
    await inspect(browser,390,"reduce");
    console.log("PASS: desktop morph, mobile reduced motion, details, 12 boxes, delete confirmation, back and focus");
  } finally { if(browser) await browser.close(); server.close(); }
})().catch(err=>{ console.error(err); process.exitCode=1; });
