"""Check tab reuse and ownership without contacting a user browser."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from browser_tabs import retire_idle_tab, selected_target
from connections import NativeBrowser
from device_registry import DeviceRegistry
from browser_tabs import restore_tabs

URL = "https://example.test/"
PERSONAL = {"type": "page", "url": URL, "targetId": "personal"}


class BrowserTabsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.browser = NativeBrowser(None)
        self.tabs = []
        self.idle = False
        self.closed = []

        async def command(socket, method, params=None, session=None):
            if method == "Target.getTargets":
                return {"targetInfos": self.tabs}
            if method == "Target.createTarget":
                self.tabs.append(dict(PERSONAL, targetId="owned"))
                return {"targetId": "owned"}
            if method == "Target.attachToTarget":
                return {"sessionId": "s"}
            if method == "Runtime.evaluate":
                return {"result": {"value": self.idle}}
            if method == "Target.closeTarget":
                self.closed.append(params["targetId"])
                return {"success": True}
            self.assertIn(method, ("Target.activateTarget", "Target.detachFromTarget"))
            return {}

        self.command = self.enterContext(patch("browser_tabs.command", side_effect=command))

    async def open(self):
        async with selected_target(self.browser, URL, True) as target:
            return target

    async def test_reconnect_reuses_only_created_tabs_and_retires_them(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        registry = DeviceRegistry(str(Path(folder) / "devices.db"), "test")
        device = registry.add("test")
        self.browser.device.id = device
        restore_tabs(self.browser, registry)
        await self.open()
        self.tabs[0]["url"] += "chat/42"
        self.tabs.append(PERSONAL)
        self.browser = NativeBrowser(None)
        self.browser.device.id = device
        restore_tabs(self.browser, registry)
        self.assertEqual(await self.open(), "owned")
        self.assertEqual(len(self.tabs), 2)
        self.browser.owned_tabs["owned"] = 0
        self.idle = True
        await retire_idle_tab(self.browser)
        self.assertEqual(self.closed, ["owned"])
        self.assertFalse(registry.managed_tabs(device))

    async def test_personal_tab_reused_but_never_owned(self):
        self.tabs.append(PERSONAL)
        self.assertEqual(await self.open(), "personal")
        self.assertFalse(self.browser.owned_tabs)
        self.tabs.append(dict(PERSONAL, targetId="other"))
        self.browser.action_tabs.clear()
        with self.assertRaisesRegex(ValueError, "multiple_tabs"):
            await self.open()

    async def test_idle_only_after_timeout_and_without_active_operation(self):
        self.assertEqual(await self.open(), "owned")
        self.tabs[0]["url"] += "chat/42"
        self.tabs.append(PERSONAL)
        self.assertEqual(await self.open(), "owned")
        self.idle = True
        await retire_idle_tab(self.browser)
        self.browser.owned_tabs["owned"] = 0
        async with self.browser.operator_lock:
            await retire_idle_tab(self.browser)
        self.idle = False
        await retire_idle_tab(self.browser)
        self.assertFalse(self.closed)
        self.browser.owned_tabs["owned"] = 0
        self.idle = True
        await retire_idle_tab(self.browser)
        self.assertEqual(self.closed, ["owned"])
        self.assertFalse(self.browser.action_tabs)

    async def test_last_tab_and_changed_origin_are_protected(self):
        await self.open()
        self.idle = True
        self.browser.owned_tabs["owned"] = 0
        await retire_idle_tab(self.browser)
        self.tabs.append(PERSONAL)
        self.tabs[0]["url"] = "https://other.example/"
        self.browser.owned_tabs["owned"] = 0
        await retire_idle_tab(self.browser)
        self.assertFalse(self.closed)
        self.assertFalse(self.browser.owned_tabs)


class ParallelTests(unittest.IsolatedAsyncioTestCase):
    async def test_reverse_order_and_cancel(self):
        import asyncio
        import json
        from types import SimpleNamespace
        from browser_tabs import command

        incoming, outgoing = asyncio.Queue(), asyncio.Queue()
        browser = NativeBrowser(SimpleNamespace(send=outgoing.put,recv=incoming.get))

        async def submit(label):
            async with browser.api_pool.acquire(browser) as channel:
                return await command(channel,"Runtime.evaluate",{"label":label})

        tasks = [asyncio.create_task(submit(i)) for i in range(3)]
        requests = [json.loads(await asyncio.wait_for(outgoing.get(),1)) for _ in tasks]
        tasks[1].cancel()
        with self.assertRaises(asyncio.CancelledError):
            await tasks[1]
        await incoming.put('{"method":"Target.targetCreated"}')
        for req in reversed(requests):
            await incoming.put(json.dumps(dict(id=req["id"],result=req["params"]["label"])))
        self.assertEqual(await asyncio.wait_for(asyncio.gather(tasks[0],tasks[2]),1),[0,2])
        self.assertFalse(browser.operator_lock.locked())
        self.assertTrue(browser.api_pool.channel.reader.done())

    async def test_ecogpt_serializes_selection_until_send_only(self):
        import asyncio
        from contextlib import asynccontextmanager
        from types import SimpleNamespace
        from api import runner

        browser = NativeBrowser(SimpleNamespace(recv=asyncio.Queue().get))
        events = []
        both_sent = asyncio.Event()

        @asynccontextmanager
        async def tab(*args):
            yield "target", None

        async def select(tab, url, path, **kwargs):
            events.append(("select",path))
            await asyncio.sleep(.01)

        async def evaluate(tab, fields, **kwargs):
            if fields["kind"] == "send-button":
                events.append(("send",fields["message"]))
                if len(events) == 4:
                    both_sent.set()
            return dict(answer="",count=0,busy=False)

        async def receive(*args):
            await both_sent.wait()
            return dict(answer="ok")

        async def chat(level):
            return await runner.execute([browser],level,site=(browser.device.id,"https://ecogpt.com/"),
                selectors={name:name for name in ("input-box","send-button","answer-box")},
                paths=[[],level],rules=[],system={},turns=[("user",level)],
                prefs=dict(memory=False,structured=False),scope="",emit=None)

        with patch.multiple(runner,request_tab=tab,apply_steps=select,evaluate=evaluate,receive=receive):
            answers = await asyncio.wait_for(asyncio.gather(chat("low"),chat("high")),2)
        self.assertEqual(answers,["ok","ok"])
        self.assertEqual(events,[("select","low"),("send","low"),("select","high"),("send","high")])
        self.assertFalse(browser.api_pool.eco_composer.locked())


class PageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from api.catalog import administer
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.db = DeviceRegistry(str(Path(folder)/"test.sqlite"), "test")
        self.browser = NativeBrowser(None)
        self.browser.device.id = self.db.add("fixture")
        restore_tabs(self.browser,self.db)
        self.prefs = administer(self.db,{"action":"api-list"})["settings"]

    def test_numeric_settings(self):
        from api.catalog import administer
        self.assertFalse(self.prefs["idle_page"])
        self.assertEqual(self.prefs["keep_seconds"],900)
        for key,limit in [("idle_count",10),("keep_seconds",86400)]:
            for bad in [False,0,-1,1.5,"3",limit+1]:
                with self.assertRaisesRegex(ValueError,"invalid_setting"):
                    administer(self.db,dict(action="api-settings",name=key,value=bad))
            administer(self.db,dict(action="api-settings",name=key,value=limit))
            self.assertEqual(administer(self.db,{"action":"api-list"})["settings"][key],limit)

    async def test_preload_claim_restore_and_shrink(self):
        import asyncio
        from api.page_pool import maintain, claim_idle
        tabs = {"personal":PERSONAL}
        async def command(socket,method,params):
            if method == "Target.createTarget":
                self.assertTrue(params["background"])
                target = str(len(tabs))
                tabs[target] = {"url":params["url"]}
                return {"targetId":target}
            self.assertEqual(method,"Target.closeTarget")
            self.assertNotEqual(params["targetId"],"personal")
            tabs.pop(params["targetId"])
            return {"success":True}
        self.enterContext(patch("api.page_pool.test_page",return_value=True))
        self.enterContext(patch("api.page_pool.page_value",return_value="ready"))
        self.enterContext(patch("api.page_pool.command",side_effect=command))
        self.enterContext(patch("api.page_pool.pages",side_effect=lambda *a,**kw:dict(tabs)))
        prefs = dict(self.prefs,idle_page=True,idle_count=2)
        sites = [URL,"https://other.test/"]
        for _ in range(5):
            await maintain(self.browser,prefs,sites)
        self.assertEqual(len(self.browser.idle_pages),4)
        other = NativeBrowser(None)
        other.device.id = self.browser.device.id
        restore_tabs(other,self.db)
        one,two = await asyncio.gather(*(claim_idle(other,None,URL,"#box") for _ in range(2)))
        self.assertNotEqual(one,two)
        self.assertEqual(tabs[one]["url"],URL)
        await maintain(other,prefs,sites)
        self.assertEqual(len(other.idle_pages),3)
        await maintain(other,self.prefs,sites)
        self.assertFalse(other.idle_pages)
        self.assertEqual(set(tabs),{"personal",one,two})

    async def test_fastpass_model_change_selects_on_ready_spare(self):
        import asyncio
        from types import SimpleNamespace
        from api import runner
        from api.memory import remember
        from api.page_pool import track
        browser = self.browser
        browser.socket = SimpleNamespace(recv=asyncio.Queue().get)
        url = "https://chats-ai.fastpass-panel.ir/g/demo/project"
        remember(browser,"chat",url,"first-model",[("user","first"),("assistant","hi")],"hi")
        for target in ("loading","spare"):
            track(browser,target,url,"idle")
            browser.idle_pages[target] = url
        self.enterContext(patch("api.page_pool.pages",return_value={t:{"url":url} for t in browser.idle_pages}))
        self.enterContext(patch("api.page_pool.page_value",side_effect=["loading","ready"]))
        self.enterContext(patch("browser_tabs.command",return_value={"sessionId":"fixture"}))
        create = self.enterContext(patch("api.memory.command"))
        select = self.enterContext(patch("api.runner.apply_steps"))
        self.enterContext(patch("api.runner.command",return_value={}))
        self.enterContext(patch("api.runner.evaluate",return_value=dict(answer="",count=0,busy=False)))
        self.enterContext(patch("api.runner.receive",return_value=dict(answer="done")))
        diag = {}
        await runner.execute([browser],"next",site=(browser.device.id,url),
            selectors={k:k for k in ("input-box","send-button","answer-box")},
            paths=[["second-model"],[]],rules=[],system={},
            turns=[("user","first"),("assistant","hi"),("user","next")],
            prefs=dict(memory=True,idle_page=True,structured=False,diagnostics=diag),
            scope="second-model",emit=None)
        create.assert_not_awaited()
        self.assertEqual(select.await_args.args[2],["second-model"])
        self.assertEqual(diag["tab_source"],"idle")
        self.assertEqual(set(browser.conversations),{"spare","chat"})
        self.assertEqual(browser.idle_pages,{"loading":url})

    async def test_fastpass_draft_does_not_spawn_duplicate_tabs(self):
        from api.memory import request_tab
        from api.page_pool import claim_idle,track
        url = "https://chats-ai.fastpass-panel.ir/g/demo/project"
        track(self.browser,"spare",url,"idle")
        self.browser.idle_pages["spare"] = url
        self.enterContext(patch("api.page_pool.pages",return_value={"spare":{"url":url}}))
        self.enterContext(patch("api.page_pool.page_value",side_effect=["draft","loading","ready"]))
        with self.assertRaisesRegex(ValueError,"input_not_empty"):
            await claim_idle(self.browser,None,url,"#box")
        self.assertEqual(await claim_idle(self.browser,None,url,"#box"),"spare")
        with patch("browser_tabs.command",return_value={"sessionId":"fixture"}), patch("api.memory.command") as cmd:
            with self.assertRaisesRegex(ValueError,"input_not_empty"):
                async with request_tab(self.browser,url,"spare",None):
                    raise ValueError("input_not_empty")
            cmd.assert_not_awaited()
        self.assertEqual(self.browser.idle_pages,{"spare":url})
        self.assertNotIn("spare",self.browser.api_used)

    async def test_spare_audit_recovers_only_recent_completed_project_echo(self):
        from api.page_pool import maintain,remember_input,track
        from api.keys import digest
        url = "https://chats-ai.fastpass-panel.ir/g/demo/project"
        track(self.browser,"spare",url,"idle")
        self.browser.idle_pages["spare"] = url
        prefs = dict(self.prefs,idle_page=True)
        info = {"url":"about:blank"}
        self.enterContext(patch("api.page_pool.pages",return_value={"spare":info}))
        probe = self.enterContext(patch("api.page_pool.page_value",return_value="echo_cleared"))
        with patch("api.page_pool.monotonic",return_value=0):
            remember_input(self.browser,url,"old")
        with patch("api.page_pool.monotonic",return_value=90):
            remember_input(self.browser,url,"done")
            await maintain(self.browser,prefs,[url],audit=True)
            probe.assert_not_awaited()
            info["url"] = url
            await maintain(self.browser,prefs,[url],audit=True)
            self.assertEqual(probe.await_args.kwargs["completed"],[digest("done")])
            self.assertTrue(probe.await_args.kwargs["recoverEcho"])
            self.assertEqual(self.browser.idle_pages,{"spare":url})

    async def test_probe_recovery_rechecks_before_claiming_and_never_repeats(self):
        from api.page_pool import claim_idle
        self.browser.idle_pages["spare"] = URL
        self.browser.owned_tabs["spare"] = float("inf")
        self.enterContext(patch("api.page_pool.pages",return_value={"spare":{"url":URL}}))
        for result in ("draft","ready"):
            diag = {}
            with patch("api.page_pool.page_value",side_effect=["probe_cleared",result]) as check:
                target = await claim_idle(self.browser,None,URL,"#composer",diag)
            self.assertEqual(target,"spare" if result == "ready" else None)
            self.assertEqual([c.kwargs["recoverProbe"] for c in check.call_args_list],[True,False])
            self.assertTrue(diag["probe_cleanup"])
            self.assertEqual(diag["idle_result"], result)

    async def test_guarded_retirement(self):
        from time import monotonic
        from api.page_pool import maintain
        from api.memory import remember
        remember(self.browser,"chat",URL,"k",[("assistant","hi")],"hi")
        self.browser.api_used["chat"] = (URL,monotonic()-30)
        prefs = dict(self.prefs,keep_seconds=5)
        self.enterContext(patch("api.page_pool.pages",return_value={"chat":{"url":URL+"c/42"},"personal":PERSONAL}))
        check = self.enterContext(patch("api.page_pool.test_page",return_value=False))
        close = self.enterContext(patch("api.page_pool.command",return_value={"success":True}))
        await maintain(self.browser,dict(prefs,keep_alive=False),[URL])
        check.assert_not_called()
        await maintain(self.browser,prefs,[URL])
        check.return_value = True
        async with self.browser.operator_lock:
            await maintain(self.browser,prefs,[URL])
        close.assert_not_called()
        await maintain(self.browser,prefs,[URL])
        close.assert_called_once_with(None,"Target.closeTarget",{"targetId":"chat"})
        self.assertFalse(self.db.managed_tabs(self.browser.device.id))

    def test_still_open_chat_after_retirement_deadline_requires_scope_and_prefix(self):
        from time import monotonic
        from api.memory import continuation,remember
        history = [("user","first"),("assistant","answer")]
        remember(self.browser,"chat",URL,"scope",history,"answer")
        self.browser.api_used["chat"] = (URL,monotonic()-197)
        prefs = dict(self.prefs,keep_seconds=120)
        turns = history+[("user","second")]
        self.assertIsNone(continuation(self.browser,"other",turns,prefs)[0])
        self.assertIsNone(continuation(self.browser,"scope",[("user","changed")]+turns[1:],prefs)[0])
        self.assertEqual(continuation(self.browser,"scope",turns,prefs)[:2],("chat",2))
        self.assertIsNone(continuation(self.browser,"scope",turns,prefs)[0])

    async def test_loading_project_rechecks_only_before_typing(self):
        from api.runner import prepare_editor
        for state in ("loading","blocked","redirected","different_editor"):
            diag = {}
            responses = [{},{"result":{"value":state}}]
            with patch("api.runner.command",side_effect=responses), patch(
                "api.runner.wait_control",side_effect=[ValueError("element_missing"),None]
            ) as wait:
                work = prepare_editor(None,(None,"session"),"https://chats-ai.fastpass-panel.ir/",True,diag)
                if state == "loading":
                    await work
                    self.assertEqual(wait.await_count,2)
                    self.assertEqual(diag["editor_state"],"recovered")
                else:
                    with self.assertRaisesRegex(ValueError,"element_missing"):
                        await work
                    self.assertEqual(wait.await_count,1)
                    self.assertEqual(diag["editor_state"],state)
                self.assertTrue(all(call.kwargs["check"] for call in wait.await_args_list))

    async def test_fastpass_stream_before_final_render(self):
        from api.runner import receive
        from api.reply import Output
        for panel in (True, False):
            clock = [0.]
            frames = []
            async def tick(seconds):
                clock[0] += seconds
            async def emit(delta):
                frames.append((clock[0],delta))
            async def run(kind,**fields):
                self.assertEqual(kind,"answer-box")
                index = min(int(clock[0]*5),3)
                return dict(answer=("1","Ocean","Oceans","Oceans.")[index],
                            count=2,busy=index<3,provisional=index<3)
            prefs = dict(self.prefs,live=True,structured=False,replace_preview=panel,diagnostics={})
            with patch("api.runner.monotonic",side_effect=lambda:clock[0]), patch("api.runner.asyncio.sleep",tick):
                row = await receive(run,None,None,"https://chats-ai.fastpass-panel.ir/",{},
                                    dict(answer="Old",count=1),Output(emit),prefs)
            self.assertEqual(row["answer"],"Oceans.")
            self.assertEqual([delta for _,delta in frames],
                             ["1",{"replace":"Ocean"},"s","."] if panel else ["Ocean","s."])
            self.assertLess(frames[0][0],.6)
            self.assertEqual(prefs["diagnostics"]["live_body_chunks"],3 if panel else 1)
            self.assertEqual(prefs["diagnostics"]["stream_chunks"],len(frames))

    async def test_late_fastpass_body_after_thinking_never_sends_again(self):
        from api.runner import receive
        from api.reply import Output
        clock = [0.]
        async def tick(seconds):
            clock[0] += seconds
        async def run(kind,**fields):
            self.assertEqual(kind,"answer-box")
            pending = clock[0] < 32
            return dict(answer="" if pending else "done",busy=pending,waiting_for_body=pending,
                        count=int(not pending),accepted=True)
        prefs = dict(self.prefs,live=False,structured=False,diagnostics={})
        with patch("api.runner.monotonic",side_effect=lambda:clock[0]), patch("api.runner.asyncio.sleep",tick):
            row = await receive(run,None,None,"https://chats-ai.fastpass-panel.ir/",{},
                                dict(answer="",count=0),Output(None),prefs)
        self.assertEqual(row["answer"],"done")
        self.assertTrue(prefs["diagnostics"]["prompt_accepted"])
        self.assertGreaterEqual(prefs["diagnostics"]["first_text_ms"],32000)

    async def test_completed_draft_hashes_are_scoped_and_expire(self):
        from api.page_pool import remember_input, claim_idle
        from api.keys import digest
        self.browser.idle_pages["spare"] = URL
        self.browser.owned_tabs["spare"] = float("inf")
        self.enterContext(patch("api.page_pool.pages",return_value={"spare":{"url":URL}}))
        with patch("api.page_pool.monotonic",return_value=0):
            remember_input(self.browser,URL,"expired")
        remember_input(self.browser,"https://other.test/","unrelated")
        with patch("api.page_pool.monotonic",return_value=901):
            remember_input(self.browser,URL,"complete")
            with patch("api.page_pool.page_value",side_effect=["echo_cleared","ready"]) as check:
                diag = {}
                self.assertEqual(await claim_idle(self.browser,None,URL,"#composer",diag),"spare")
        self.assertEqual(check.call_args_list[0].kwargs["completed"],[digest("complete")])
        self.assertFalse(check.call_args_list[1].kwargs["recoverProbe"])
        self.assertTrue(diag["echo_cleanup"])

    def test_responses_tool_identity(self):
        from api.memory import remember, continuation
        from api.protocol import parse, Frames, delivered
        req = dict(model="m",input="hello",tools=[dict(type="function",name="weather")])
        history = parse(req,True)[0][:-1]
        result = Frames("uid",req,True).result('{"tool_calls":[{"name":"weather","arguments":{"city":"Qom"}}]}')
        call = result["output"][0]
        remember(self.browser,"tab",URL,"scope",history+delivered(result),"raw")
        req["input"] = [dict(role="user",content="hello"),call,
                        dict(type="function_call_output",call_id=call["call_id"],output="sunny")]
        turns = parse(req,True)[0][:-1]
        self.assertIsNone(continuation(self.browser,"other",turns,self.prefs)[0])
        self.assertIsNone(continuation(self.browser,"scope",[("user","changed")]+turns[1:],self.prefs)[0])
        self.assertEqual(continuation(self.browser,"scope",turns,self.prefs)[:2],("tab",2))
        self.assertIsNone(continuation(self.browser,"scope",turns,self.prefs)[0])
