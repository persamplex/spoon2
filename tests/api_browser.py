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
from browser_tabs import pages, command, attached
from api.page_pool import maintain
from api.catalog import administer

HTML = r"""<button id="pro" onclick="window.model='pro'">Pro</button>
<input id="power" type="range" min="0" max="2" value="0">
<textarea id="input">old draft</textarea>
<button id="send" onclick="submitTurn()">Send</button>
<script>
function submitTurn() {
 const a=document.body.appendChild(document.createElement('div'));
 const field=document.querySelector('#input');
 const previous=!!document.querySelector('#answer');
 const compactTurn=!field.value.includes('large-spec-');
 const prompt=field.value.split('\n\n')[0];
 field.value='';
 const answer=[window.model || 'default',power.value,prompt].join('/');
 a.id='answer'; a.ariaBusy='true';
 a.textContent='{"content":"'+answer.slice(0,3);
 if(prompt==='user: live-test') {
   a.textContent='{"content":"First segment';
   setTimeout(()=> { a.textContent='{"content":"First segment next ST'; },400);
   setTimeout(()=> {
     a.textContent=JSON.stringify({content:"First segment next STOP hidden",tool_calls:[]});
     a.ariaBusy='false';
   },900);
   return;
 }
 if(prompt==='broken') a.textContent='invalid';
 setTimeout(()=> {
   a.textContent=prompt==='broken' ? 'invalid' : JSON.stringify({
     content:prompt.startsWith('Your previous response') ? 'fixed' : answer,
     tool_calls:[{name:"never-stream-this"}]
   });
   if(prompt==='user: repair-tool') a.textContent='{"tool_calls":[{"name":"unlisted","arguments":{}}]}';
   if(prompt==='user: weather' || (prompt.startsWith('Reformat your previous response only.') &&
       prompt.includes('unknown_tool') && prompt.includes('["weather"]'))) a.textContent=JSON.stringify({
     content:null,tool_calls:[{name:"weather",arguments:{city:"Tehran"}}]
   });
   if(previous && compactTurn && prompt.startsWith('tool: ') && prompt.includes('sunny'))
     a.textContent=JSON.stringify({content:"continued",tool_calls:[]});
   a.ariaBusy='false';
 },450);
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
            models = (await sdk.models.list()).data
            assert [m.id for m in models].count("auto") == 1
            default, pro = [m for m in models if m.id != "auto"]
            assert (await sdk.models.retrieve(pro.id)).id == pro.id
            args = dict(model=pro.id,reasoning_effort="high",messages=[dict(role="user",content="hello")])
            answer = await sdk.chat.completions.create(**args)
            assert answer.choices[0].message.content == "pro/2/hello"
            args["messages"].extend([dict(role="assistant",content="pro/2/hello"),dict(role="user",content="next")])
            chunks = await sdk.chat.completions.create(**args,stream=True)
            parts = [c.choices[0].delta.content or "" async for c in chunks]
            assert "".join(parts) == "pro/2/next" and len(list(filter(bool,parts))) >= 2, parts
            assert len(bridge.conversations) == 1
            for target in list(bridge.conversations):
                await command(bridge.socket,"Target.closeTarget",{"targetId":target})
            # Consume a ready page, then reuse the same target for a tool result.
            # Only the tool output and a short guide should reach the second turn.
            url = str(website.make_url("/"))
            prefs = dict(record["settings"],idle_page=True,keep_seconds=1)
            administer(registry,dict(action="api-settings",name="idle_page",enabled=True))
            await maintain(bridge,prefs,[url])
            warm, = bridge.idle_pages
            await asyncio.sleep(.5)
            async with attached(bridge.socket,warm) as (sock,sid):
                await command(sock,"Runtime.evaluate",{"expression":"document.querySelector('#input').value=''"},sid)
                # Headless Shell reports every page as focused. Simulate a hidden tab.
                await command(sock,"Runtime.evaluate",{"expression":"""
                    Object.defineProperty(document,"hidden",{value:true});
                    document.hasFocus=()=>false;
                    performance.getEntriesByType=()=>[{name:"hidden",startTime:0}];
                """},sid)
            fn = dict(name="weather",parameters={"type":"object"},description="large-spec-"+"a"*1200)
            tools = [dict(type="function",function=fn)]
            turns = [dict(role="user",content="weather")]
            result = await sdk.chat.completions.create(model=default.id,tools=tools,messages=turns)
            assert warm in bridge.conversations and not bridge.idle_pages
            await maintain(bridge,dict(prefs,keep_seconds=900),[url])
            spare, = bridge.idle_pages
            assert spare != warm
            call = result.choices[0].message.tool_calls[0]
            turns += [result.choices[0].message.model_dump(exclude_none=True),
                      dict(role="tool",tool_call_id=call.id,content="sunny")]
            result = await sdk.chat.completions.create(model=default.id,tools=tools,messages=turns)
            assert result.choices[0].message.content=="continued"
            assert warm in bridge.conversations and spare in bridge.idle_pages
            await asyncio.sleep(1.2)
            await maintain(bridge,prefs,[url])
            await asyncio.sleep(.2)
            assert warm not in await pages(bridge)
            assert spare in bridge.idle_pages
            administer(registry,dict(action="api-settings",name="idle_page",enabled=False))
            await command(bridge.socket,"Target.closeTarget",{"targetId":spare})
            async with asyncio.timeout(3):
                while spare in await pages(bridge):
                    await asyncio.sleep(.05)
            await maintain(bridge,dict(prefs,idle_page=False),[url],audit=True)
            administer(registry,dict(action="api-settings",name="memory",enabled=False))
            limited = await sdk.chat.completions.create(model=default.id,max_completion_tokens=1,
                messages=[dict(role="user",content="limit")],temperature=0,stream=True,
                stream_options={"include_usage":True})
            chunks = [c async for c in limited]
            assert chunks[-2].choices[0].finish_reason == "length"
            assert chunks[-1].usage.completion_tokens == 1 and not chunks[-1].choices
            fn = dict(name="weather",parameters={"type":"object"})
            tools = [dict(type="function",function=fn)]
            stream = await sdk.chat.completions.create(model=default.id,tools=tools,tool_choice="auto",
                messages=[dict(role="user",content="live-test")],max_completion_tokens=1024,stop=["STOP"],
                stream=True,stream_options={"include_usage":True})
            chunks = [c async for c in stream]
            parts = [c.choices[0].delta.content for c in chunks if c.choices and c.choices[0].delta.content]
            assert parts == ["First segment"," next "],parts
            assert chunks[-1].usage and not chunks[-1].choices
            stream = await sdk.responses.create(model=default.id,input="live-test",
                tools=[dict(type="function",**fn)],max_output_tokens=1024,stream=True)
            events = [e async for e in stream]
            parts = [e.delta for e in events if e.type=="response.output_text.delta"]
            assert len(parts)>=2 and "".join(parts)=="First segment next STOP hidden",parts
            assert events[-1].type=="response.completed"
            assert [e.sequence_number for e in events]==list(range(len(events)))
            result = await sdk.chat.completions.create(model=default.id,tools=tools,tool_choice="auto",
                messages=[dict(role="user",content="weather")],max_completion_tokens=2048)
            call = result.choices[0].message.tool_calls[0]
            assert call.function.name == "weather" and result.choices[0].finish_reason == "tool_calls"
            stream = await sdk.responses.create(model=default.id,input="weather",
                tools=[dict(type="function",**fn)],stream=True)
            events = [e async for e in stream]
            assert events[-1].response.output[0].name == "weather"
            assert any(e.type=="response.function_call_arguments.delta" for e in events)
            fixed = await sdk.chat.completions.create(model=default.id,tools=tools,
                messages=[dict(role="user",content="repair-tool")],tool_choice="required")
            assert fixed.choices[0].message.tool_calls[0].function.name == "weather"
            repaired = await sdk.responses.create(model=default.id,input="broken")
            assert repaired.output_text == "fixed"
            prompts = [f"parallel-{i}" for i in range(6)]
            batch = asyncio.gather(*(sdk.responses.create(model=default.id,input=text) for text in prompts))
            peak = 0
            while not batch.done():
                peak = max(peak,bridge.api_pool.active)
                await asyncio.sleep(.05)
            assert [r.output_text for r in await batch] == ["default/0/"+p for p in prompts]
            assert peak == 4 and not bridge.operator_lock.locked(), peak
            stream = await sdk.responses.create(model=default.id,input="test",stream=True)
            assert "".join([e.delta async for e in stream if e.type=="response.output_text.delta"]) == "default/0/test"
        await asyncio.sleep(.2)
        assert set(await pages(bridge)) == initial
        print("PASS SDK models, chat, responses, SSE, model/effort controls, continuation, correction and cleanup")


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
