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
