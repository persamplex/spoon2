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
        self.assertEqual(len((await response.json())["data"]),2)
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

    async def test_no_send_on_bad_input(self):
        for fields, status in [({"tools":[]},400),({"input":[]},400),({"model":"missing"},404),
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
        self.assertEqual(len(models),4)
        for model in models:
            r = await self.http.post("/v1/responses",headers=headers,json=dict(model=model["id"],input="hi"))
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
