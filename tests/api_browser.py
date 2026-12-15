"""Official SDK -> HTTP -> real Chromium -> local test site, no external messages."""
import asyncio
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace

from aiohttp import web
from aiohttp.test_utils import TestServer
from openai import AsyncOpenAI

from browser_integration import Browser
from test_server_api import DeviceRegistry, create_api, provision
from connections import NativeBrowser
from browser_tabs import pages

HTML = """<button id="pro" onclick="window.model='pro'">Pro</button>
<input id="power" type="range" min="0" max="2" value="0">
<textarea id="input"></textarea>
<button id="send" onclick="submitTurn()">Send</button>
<script>
function submitTurn() {
 const a=document.body.appendChild(document.createElement('div'));
 a.id='answer'; a.ariaBusy='true'; a.textContent='partial';
 setTimeout(()=> {
   a.textContent=[window.model || 'default',power.value,document.querySelector('#input').value].join('/');
   a.ariaBusy='false';
 },200);
}
</script>"""


async def exercise(folder, browser):
    async def fixture(request):
        return web.Response(text=HTML, content_type="text/html")
    app = web.Application()
    app.router.add_get("/",fixture)
    async with TestServer(app) as website:
        registry = DeviceRegistry(str(folder/"sites.db"), "test")
        device, record = provision(registry,str(website.make_url("/")))
        bridge = NativeBrowser(browser.socket)
        bridge.device.id = device
        initial = set(await pages(bridge))
        service = create_api(SimpleNamespace(registry=registry,native_browsers={bridge}))
        async with TestServer(service) as server, AsyncOpenAI(api_key=record["key"],
                base_url=str(server.make_url("/v1")),max_retries=0,timeout=40) as sdk:
            default, pro = (await sdk.models.list()).data
            assert (await sdk.models.retrieve(pro.id)).id == pro.id
            args = dict(model=pro.id,reasoning_effort="high",messages=[dict(role="user",content="hello")])
            answer = await sdk.chat.completions.create(**args)
            assert answer.choices[0].message.content == "pro/2/hello"
            chunks = await sdk.chat.completions.create(**args,stream=True)
            assert "".join([c.choices[0].delta.content or "" async for c in chunks]) == "pro/2/hello"
            reply = await sdk.responses.create(model=default.id,input="again")
            assert reply.output_text == "default/0/again"
            stream = await sdk.responses.create(model=default.id,input="test",stream=True)
            assert "".join([e.delta async for e in stream if e.type=="response.output_text.delta"]) == "default/0/test"
        await asyncio.sleep(.2)
        assert set(await pages(bridge)) == initial
        print("PASS SDK models, chat, responses, SSE, model/effort controls, fresh tabs and cleanup")


async def main():
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        proc = subprocess.Popen([sys.argv[1],"--headless","--no-sandbox","--disable-dev-shm-usage",
            "--remote-debugging-port=0","--user-data-dir="+temp,"about:blank"],stderr=subprocess.DEVNULL)
        try:
            browser = Browser(proc,folder)
            await browser.open()
            await exercise(folder,browser)
            await browser.socket.close()
        finally:
            proc.terminate()
            proc.wait(timeout=10)


asyncio.run(main())
