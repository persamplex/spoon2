"""Contract tests for the HTTP service without touching a live device."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from contextlib import closing

from aiohttp.test_utils import TestClient, TestServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from api.catalog import administer
from api.http import create_api
from device_registry import DeviceRegistry


def provision(registry, url):
    device = registry.add("Fixture")
    with closing(registry.connect()) as db, db:
        db.execute("INSERT INTO sites VALUES (?,?)", (device,url))
        db.execute("INSERT INTO verified_site_actions VALUES (?,?)", (device,url))
        for kind, css in [("input-box","#input"),("send-button","#send"),("answer-box","#answer")]:
            db.execute("INSERT INTO site_action_selectors VALUES (?,?,?,?)", (device,url,kind,css))
        for kind, name, steps in [("models","Pro",[["#pro"]]),("thinking","Hard",[["#power","2"]])]:
            db.execute("INSERT INTO site_choices VALUES (?,?,?,?,?)", (device,url,kind,name,json.dumps(steps)))
    return device, administer(registry, {"action":"api-create","id":device,"url":url})


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.db = DeviceRegistry(str(Path(folder)/"site.db"), "fixture")
        self.device, self.created = provision(self.db,"https://example.test/")
        self.model = next(iter(self.created["sites"][0]["models"]))
        self.calls = []
        async def run(browsers, prompt, **plan):
            self.calls.append((prompt,plan))
            if prompt == "busy":
                raise ValueError("browser_busy")
            return "سلام"
        self.http = TestClient(TestServer(create_api(SimpleNamespace(registry=self.db,native_browsers=[]),run)))
        await self.http.start_server()
        self.addAsyncCleanup(self.http.close)
        self.headers = {"Authorization":"Bearer "+self.created["key"]}

    async def test_scope_and_revocation(self):
        self.assertEqual((await self.http.get("/v1/models")).status,401)
        _, other = provision(self.db,"https://other.test/")
        response = await self.http.get("/v1/models",headers=self.headers)
        ids = [row["id"] for row in (await response.json())["data"]]
        self.assertCountEqual(ids, [*self.created["sites"][0]["models"], "auto"])
        foreign = next(iter(other["sites"][-1]["models"]))
        self.assertEqual((await self.http.get("/v1/models/"+foreign, headers=self.headers)).status,404)
        listed = administer(self.db,{"action":"api-list"})
        self.assertNotIn(self.created["key"],json.dumps(listed))
        administer(self.db,{"action":"api-revoke","key_id":self.created["keys"][0]["id"]})
        self.assertEqual((await self.http.get("/v1/models",headers=self.headers)).status,401)

    async def test_chat_and_responses(self):
        data = dict(model=self.model, messages=[dict(role="user",content="hello")])
        r = await self.http.post("/v1/chat/completions",headers=self.headers,json=data)
        self.assertEqual((await r.json())["choices"][0]["message"]["content"], "سلام")
        self.assertTrue(r.headers["x-request-id"].startswith("req_"))
        for path, body, marker in [("chat/completions",data,"data: [DONE]"),
                                   ("responses",dict(model=self.model,input="hi"),"response.completed")]:
            r = await self.http.post("/v1/"+path,headers=self.headers,json=dict(body,stream=True))
            self.assertIn(marker, await r.text())
        self.assertEqual(len(self.calls),3)

    async def test_safe_request_diagnostics(self):
        data = dict(model=self.model,messages=[dict(role="user",content="private-message")])
        with self.assertLogs("spoon2",level="INFO") as logs:
            r = await self.http.post("/v1/chat/completions",headers=self.headers,json=data)
            self.assertEqual(r.status,200)
            bad = await self.http.post("/v1/chat/completions",headers=self.headers,
                                       json=dict(data, max_completion_tokens=0))
            self.assertEqual(bad.status,400)
        records = [json.loads(entry.getMessage()) for entry in logs.records]
        selected = [rec for rec in records if "req_"+rec["trace_id"]==r.headers["x-request-id"]]
        self.assertEqual([rec["event"] for rec in selected],["api.plan","api.browser","api.request"])
        self.assertEqual(selected[0]["input_chars"],15)
        self.assertEqual(records[-1]["outcome"],"invalid_value")
        for value in ("private-message",self.created["key"],"سلام",self.model):
            self.assertNotIn(value,json.dumps(records,ensure_ascii=False))

    async def test_live_text_before_generation_finishes(self):
        import asyncio
        released = asyncio.Event()
        async def run(browsers, prompt, **plan):
            self.assertTrue(plan["prefs"]["live"])
            await plan["emit"]("First sentence. ST")
            await released.wait()
            await plan["emit"]("OP not sent")
            return '{"content":"First sentence. STOP not sent","tool_calls":[]}'
        http = TestClient(TestServer(create_api(SimpleNamespace(registry=self.db,native_browsers=[]),run)))
        await http.start_server()
        self.addAsyncCleanup(http.close)
        body = dict(model=self.model,stream=True,stream_options={"include_usage":True},
                    messages=[dict(role="user",content="hello")],max_completion_tokens=512,
                    tools=[dict(type="function",function=dict(name="weather"))],stop=["STOP"])
        try:
            async with asyncio.timeout(3):
                r = await http.post("/v1/chat/completions",headers=self.headers,json=body)
                await r.content.readuntil(b"\n\n")
                frame = await r.content.readuntil(b"\n\n")
                self.assertEqual(json.loads(frame[6:])["choices"][0]["delta"]["content"],"First sentence. ")
        finally:
            released.set()
        tail = await r.content.read()
        self.assertNotIn(b"not sent",tail)
        self.assertNotIn(b"First sentence",tail)
        self.assertTrue(tail.endswith(b"data: [DONE]\n\n"))

    def test_streaming_budgets_and_stops(self):
        from api.options import limit,live_prefix
        for text,options in [
            ("سلام دنیا 🌐 one two",dict(max_completion_tokens=3)),
            ("Hello world! This is long",dict(max_output_tokens=2)),
            ("Hello stop here",dict(stop=["op","stop"])),
            ("hello END and more",dict(stop="END",max_tokens=10))]:
            answer,_ = limit(text,options)
            previous = ""
            for i in range(len(text)+1):
                prefix = live_prefix(text[:i],options)
                self.assertTrue(prefix.startswith(previous))
                self.assertTrue(answer.startswith(prefix))
                previous = prefix

    async def test_opencode_options(self):
        data = dict(model=self.model, messages=[dict(role="user",content="hello")],
                    max_completion_tokens=50, temperature=0, top_p=1, tools=[],
                    stop=["ام"], stream=True, stream_options={"include_usage":True})
        r = await self.http.post("/v1/chat/completions",headers=self.headers,json=data)
        self.assertEqual(r.status,200)
        lines = (await r.text()).strip().split("\n\n")
        self.assertEqual(lines[-1],"data: [DONE]")
        chunks = [json.loads(line[6:]) for line in lines[:-1]]
        self.assertEqual(chunks[1]["choices"][0]["delta"]["content"],"سل")
        self.assertEqual(chunks[-1]["choices"],[])
        self.assertGreater(chunks[-1]["usage"]["completion_tokens"],0)
        self.assertEqual(len(self.calls),1)

    async def test_invalid_budget_and_schema(self):
        data = dict(model=self.model,messages=[dict(role="user",content="x")])
        for option in [dict(max_completion_tokens=v) for v in (0,-1,True,0.2,"5")] + [
            dict(max_tokens=2,max_completion_tokens=1),dict(temperature=3),dict(tool_choice="required"),
            dict(response_format={"type":"json_schema","json_schema":{"schema":{"$ref":"https://example.test/"}}})]:
            r = await self.http.post("/v1/chat/completions",headers=self.headers,json=data|option)
            self.assertEqual(r.status,400,option)
        self.assertFalse(self.calls)

    def test_limit_and_incomplete(self):
        from api.protocol import Frames
        for responses,key in [(False,"max_tokens"),(False,"max_completion_tokens"),(True,"max_output_tokens")]:
            frames = Frames("abc",{"model":"test",key:1},responses)
            result = frames.result("Hello world!")
            if responses:
                self.assertEqual(result["status"],"incomplete")
                self.assertEqual(result["output"][0]["content"][0]["text"],"Hello")
                blocks = b"".join(frames.blocks("Hello",result))
                self.assertIn(b"event: response.incomplete",blocks)
                self.assertNotIn(b"world",blocks)
            else:
                self.assertEqual(result["choices"][0]["finish_reason"],"length")
                self.assertEqual(result["choices"][0]["message"]["content"],"Hello")

    async def test_invalid_structured_reply_is_not_logged_as_success(self):
        data = dict(model=self.model, messages=[dict(role="user",content="hello")],
                    tools=[dict(type="function",function=dict(name="weather"))],stream=True)
        with self.assertLogs("spoon2",level="INFO") as logs:
            r = await self.http.post("/v1/chat/completions",headers=self.headers,json=data)
        self.assertEqual(r.status,502)
        error = (await r.json())["error"]
        self.assertEqual(error["code"],"invalid_model_json")
        self.assertIn(r.headers["x-request-id"],error["message"])
        records = [json.loads(entry.getMessage()) for entry in logs.records]
        self.assertEqual(records[1]["reason"],"invalid_json")
        self.assertNotIn("سلام",json.dumps(records,ensure_ascii=False))
        with closing(self.db.connect()) as db:
            row = db.execute("SELECT outcome FROM site_logs WHERE trace_id=?",
                             (r.headers["x-request-id"][4:],)).fetchone()
            self.assertEqual(row[0],"reply_invalid_json")

    def test_function_roundtrip(self):
        from api.protocol import Frames, parse, Problem
        fn = dict(name="lookup",strict=True,parameters={"type":"object","required":["id"]})
        data = dict(model="test",tools=[dict(type="function",function=fn)],
                    messages=[dict(role="user",content="look")],tool_choice="required")
        parse(data,False)
        frames = Frames("test",data,False)
        for bad in [{"name":"other","arguments":{"id":1}},{"name":"lookup","arguments":{}}]:
            with self.assertRaises(Problem):
                frames.result(json.dumps(dict(tool_calls=[bad])))
        result = frames.result(json.dumps(dict(tool_calls=[dict(name="lookup",arguments={"id":1})])))
        msg = result["choices"][0]["message"]
        self.assertIn(b'"finish_reason":"tool_calls"',b"".join(frames.blocks(result=result)))
        data["messages"].extend([msg,dict(role="tool",tool_call_id=msg["tool_calls"][0]["id"],content="found")])
        turns,_ = parse(data,False)
        self.assertIn("found",turns[-2][1])
        self.assertIn("call_test_0",turns[-2][1])

    def test_structured_output(self):
        from api.protocol import Frames, parse, Problem
        fmt = dict(type="json_schema",name="data",schema={"type":"object","required":["ok"]})
        data = dict(model="test",input="answer",text=dict(format=fmt))
        parse(data,True)
        frames = Frames("test",data,True)
        with self.assertRaises(Problem):
            frames.result("{}")
        self.assertEqual(frames.result('{"ok":true}')["output"][0]["content"][0]["text"],'{"ok":true}')

    async def test_no_send_on_bad_input(self):
        for fields, status in [({"tools":[{"type":"bad"}]},400),({"input":[]},400),({"model":"missing"},404),
                               ({"reasoning":{"effort":"unknown"}},400),({"stream":"true"},400)]:
            data = dict(model=self.model,input="x")
            r = await self.http.post("/v1/responses",headers=self.headers,json=data | fields)
            self.assertEqual(r.status,status)
            self.assertIn("error", await r.json())
        self.assertFalse(self.calls)
        r = await self.http.post("/v1/responses",headers=self.headers,json=dict(model=self.model,input="busy"))
        self.assertEqual(r.status,429)
        self.assertEqual(r.headers["x-should-retry"],"false")


    async def test_universal_key_and_switch(self):
        provision(self.db,"https://other.test/")
        key = administer(self.db,{"action":"api-create"})["key"]
        headers = {"Authorization":"Bearer "+key}
        r = await self.http.get("/v1/models",headers=headers)
        models = (await r.json())["data"]
        self.assertEqual([m["id"] for m in models].count("auto"),1)
        self.assertEqual(len(models),5)
        for model in models:
            r = await self.http.post("/v1/responses",headers=headers,json=dict(model=model["id"],input="hi"))
            if model["id"] == "auto":
                # This fixture has no online browsers available to Auto.
                self.assertEqual(r.status,503)
                continue
            self.assertEqual(r.status,200)
        self.assertEqual(len({plan["site"] for _,plan in self.calls}),2)
        administer(self.db,dict(action="api-settings",name="global_keys",enabled=False))
        self.assertEqual((await self.http.get("/v1/models",headers=headers)).status,401)
        self.assertEqual((await self.http.get("/v1/models",headers=self.headers)).status,200)

    def test_partial_json(self):
        from api.reply import partial, decode
        text = 'سلام "content" \n 🌍'
        raw = json.dumps(dict(content=text,tool_calls=[{"content":"hidden"}]))
        for end in range(len(raw)+1):
            self.assertTrue(text.startswith(partial(raw[:end])))
        self.assertEqual(decode(raw),text)
        self.assertEqual(partial(raw),text)
        for bad in ['{}','{"content":"a","content":"b","tool_calls":[]}',"junk"]:
            self.assertIsNone(decode(bad))


    async def test_only_fresh_editor_checks_retry_navigation(self):
        from unittest.mock import AsyncMock
        from api.runner import wait_control
        run = AsyncMock(side_effect=[ValueError("wrong_tab"), {"ok":True}])
        await wait_control(run,"input-box",22,check=True,fresh=True)
        self.assertEqual(run.await_count,2)
        for args,kwargs in run.await_args_list:
            self.assertEqual((args,kwargs),(("input-box",),{"check":True}))
        run = AsyncMock(side_effect=ValueError("wrong_tab"))
        with self.assertRaisesRegex(ValueError,"wrong_tab"):
            await wait_control(run,"input-box",22,check=True,fresh=False)
        self.assertEqual(run.await_count,1)

    async def test_names_and_thinking(self):
        from site_choices import library
        site = (self.device,"https://example.test/","thinking")
        created = administer(self.db,dict(action="api-create",name="  ابزار  "))
        self.assertIn("ابزار",[k["name"] for k in created["keys"]])
        self.assertEqual(created["sites"][0]["levels"],["high"])
        with self.assertRaises(ValueError):
            administer(self.db,dict(action="api-create",name="x"*65))
        with closing(self.db.connect()) as db, db:
            item = dict(name="Deliberate",steps=[["#custom"]])
            library(db,site,dict(action="choice-save",items=[item]))
            library(db,site,dict(action="choice-map",level="medium",name="Deliberate"))
            result = library(db,site,dict(action="choice-save",previous="Deliberate",items=[dict(item,name="Reflect")]))
            self.assertEqual(result["mapping"]["medium"],"Reflect")
        body = dict(model=self.model,input="hi",reasoning={"effort":"medium"})
        r = await self.http.post("/v1/responses",headers=self.headers,json=body)
        self.assertEqual(r.status,200)
        self.assertEqual(self.calls[-1][1]["paths"][1],[["#custom"]])
        with closing(self.db.connect()) as db, db:
            result = library(db,site,dict(action="choice-delete",name="Reflect"))
            self.assertNotIn("medium",result["mapping"])

    def test_partial_escape_does_not_delay_previous_text(self):
        from api.reply import partial
        self.assertEqual(partial(r'{"content":"Hello\u0'),"Hello")
        self.assertEqual(partial(r'{"content":"Hello\ud83c'),"Hello")
