import asyncio
from contextlib import closing
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import ai_detection as ai
from device_registry import DeviceRegistry


class DetectionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.db = DeviceRegistry(str(Path(folder)/"test.db"), "fixture")
        device = self.db.add("Target")
        self.site = device, "https://example.test/"
        with closing(self.db.connect()) as db, db:
            db.execute("INSERT INTO sites VALUES (?,?)", self.site)
        self.browser = SimpleNamespace(device=SimpleNamespace(id=device), operator_lock=asyncio.Lock())
        self.progress = AsyncMock()

    def detect(self, kind):
        data = dict(id=self.site[0], url=self.site[1], kind=kind)
        return ai.detect(self.db, [self.browser], data, "fixture", self.progress)

    async def test_unverified_blocks_scan_and_model(self):
        with patch.object(ai, "inspect") as scan, patch.object(ai, "chat") as chat:
            for kind in ai.PROMPTS:
                with self.assertRaisesRegex(ValueError, "ai_unverified"):
                    await self.detect(kind)
            scan.assert_not_called()
            chat.assert_not_called()

    async def test_auto_menu_discovery(self):
        with closing(self.db.connect()) as db, db:
            db.execute("INSERT INTO verified_site_actions VALUES (?,?)", self.site)
        first = dict(documentId=5, candidates=[dict(info=dict(id=1,type="open"),ref=["#private"])])
        item = dict(name="High", steps=[["#private"],["#power","2"]])
        second = dict(documentId=5,candidates=[dict(info=dict(id=1,type="slider"),choices=[item])])
        replies = iter(['{"open":1}', '```json\n{"ids":[1]}\n```'])

        async def answer(registry, browsers, body, identity, uid, emit, on_sent):
            self.assertEqual(body["model"], "auto")
            self.assertNotIn("#private", str(body))
            await on_sent()
            return next(replies)

        with patch.object(ai, "inspect", side_effect=[first,{"opened":True},second,second]) as scan, \
                patch.object(ai, "chat", side_effect=answer):
            self.assertEqual(await self.detect("thinking"), {"items":[item]})
            self.assertEqual(scan.await_args_list[1].args[-1], ["#private"])
            self.assertIn("reading", [call.args[0] for call in self.progress.await_args_list])

    def test_rendered_language_header(self):
        row = dict(info=dict(id=1,type="open"),ref=["#menu"])
        for text in ['json\n\n{"open":1}', 'JSON\n{"open":1}', '{"open":1}']:
            self.assertEqual(ai.decision(text, [row], "thinking"), {"open":row})
        with self.assertRaisesRegex(ValueError, "ai_invalid"):
            ai.decision('{"open":1} {"open":2}', [row], "thinking")

    def test_typographic_json_keys_do_not_relax_id_checks(self):
        row = dict(info=dict(id=1, type="slider"))
        self.assertEqual(ai.decision('{“ids”:[1]}', [row], "thinking"), {1:row})
        for raw in ['{“ids”:[“1”]}', '{“ids”:[2]}', '{"ids":[1],“ids”:[1]}', '{"ids":[1],"open":1}']:
            with self.assertRaisesRegex(ValueError, "ai_invalid"):
                ai.decision(raw, [row], "thinking")

    async def test_bound_power_rechecked_without_second_model_reply(self):
        with closing(self.db.connect()) as db, db:
            db.execute("INSERT INTO verified_site_actions VALUES (?,?)", self.site)
        opener = dict(info=dict(id=1, type="open", opens="reasoning effort"), ref=["#composer"])
        closed = dict(documentId=5, candidates=[opener])
        names = ["Instant", "Medium", "High"]
        choices = [dict(name=name, steps=[["#composer"], ["#power", str(i)]]) for i,name in enumerate(names)]
        slider = dict(info=dict(id=1, type="slider", levels=names), choices=choices)
        opened = dict(documentId=5, candidates=[slider])
        for reply in ['{"open":1}', 'not JSON', '{}']:
            with patch.object(ai, "inspect", side_effect=[closed, {"opened":True}, opened, opened]) as scan, \
                    patch.object(ai, "chat", return_value=reply) as chat:
                self.assertEqual(await self.detect("thinking"), {"items":choices})
                chat.assert_awaited_once()
                self.assertEqual(scan.await_args_list[1].args[-1], opener["ref"])
                self.assertEqual(scan.await_args_list[-1].kwargs["selected"], {1:slider})
        with patch.object(ai, "inspect", side_effect=[opened, opened]), patch.object(ai, "chat") as chat:
            self.assertEqual(await self.detect("thinking"), {"items":choices})
            chat.assert_not_awaited()
        with patch.object(ai, "inspect", side_effect=[opened, closed] * 3), patch.object(ai, "chat") as chat:
            with self.assertRaisesRegex(ValueError, "ai_changed"):
                await self.detect("thinking")
            chat.assert_not_awaited()

    async def test_ambiguous_thinking_openers_never_click_on_invalid_reply(self):
        with closing(self.db.connect()) as db, db:
            db.execute("INSERT INTO verified_site_actions VALUES (?,?)", self.site)
        rows = [dict(info=dict(id=i,type="open",opens="reasoning effort"),ref=[f"#menu{i}"]) for i in (1,2)]
        with patch.object(ai,"inspect",return_value=dict(documentId=5,candidates=rows)) as scan, \
                patch.object(ai,"chat",return_value='{"open":99}'):
            with self.assertRaisesRegex(ValueError, "ai_invalid"):
                await self.detect("thinking")
            self.assertTrue(all(len(call.args) == 5 for call in scan.await_args_list))

    def test_refuse_arbitrary_clicks_and_wrong_control_types(self):
        rows = [dict(info=dict(id=1,type="editor"))]
        for reply in ['{"open":"#delete"}','{"open":1}','{"ids":[99]}','{"ids":[true]}','bad']:
            with self.assertRaisesRegex(ValueError, "ai_invalid"):
                ai.decision(reply, rows, "models")
        with self.assertRaisesRegex(ValueError, "ai_invalid"):
            ai.decision('{"send":1}', rows, "chat")

    def test_correct_stale_menu_path_without_losing_effort(self):
        from site_choices import library
        site = (*self.site, "thinking")
        old, new = [["#old"]], [["#new"]]
        with closing(self.db.connect()) as db, db:
            library(db, site, dict(action="choice-save",items=[dict(name="Strong",steps=old)]))
            library(db, site, dict(action="choice-map",name="Strong",level="high"))
            update = dict(action="choice-save",items=[dict(name="Strong",steps=new,replaceSteps=old)])
            result = library(db, site, update)
            self.assertEqual(result["mapping"]["high"], "Strong")
            self.assertEqual(result["items"][0]["steps"], new)
            with self.assertRaisesRegex(ValueError, "choice_changed"):
                library(db, site, update)

    async def test_cancel_during_temporary_input_cleans_only_probe(self):
        row = dict(info=dict(type="editor", composer=True), selector="#prompt")
        async def cancel():
            raise asyncio.CancelledError
        with patch.object(ai, "evaluate", new_callable=AsyncMock) as run:
            with self.assertRaises(asyncio.CancelledError):
                await ai.inspect_chat(None, "https://example.test/", {"candidates":[row]}, cancel, None)
            inserted, removed = [call.args[1] for call in run.await_args_list]
            self.assertTrue(inserted["requireEmpty"])
            self.assertEqual(removed["undoProbe"], inserted["message"])

    def test_auto_avoids_silent_site_after_restart_and_recovers(self):
        from api.auto import detection_costs, choose
        from site_logs import activity
        device, url = self.site
        other = (device, "https://other.test/")
        with closing(self.db.connect()) as db, db:
            db.execute("INSERT INTO sites VALUES (?,?)", other)
        self.browser.api_pool = SimpleNamespace(slots=asyncio.Semaphore(4), active=0)
        routes = {"a":(self.site, {}, {}), "b":(other, {}, {})}

        def record(site, outcome):
            activity(self.db, dict(id=device,url=site[1]), "api-chat", outcome, "test")

        def pick():
            with closing(self.db.connect()) as db:
                prefs = dict(memory=False, detection_costs=detection_costs(db, routes))
            return choose(routes, [self.browser], None, None, [], prefs)

        record(other, "ok")
        record(self.site, "no_reply")
        self.assertEqual(pick(), "b")
        record(self.site, "ok")
        self.assertEqual(pick(), "a")

    async def test_invalid_and_partial_answer_get_fresh_context(self):
        with closing(self.db.connect()) as db, db:
            db.execute("INSERT INTO verified_site_actions VALUES (?,?)", self.site)
        rows = [dict(info=dict(id=i,type="option",model=name), detail=dict(inMenu=True),
                     choices=[dict(name=name,steps=[["#local",name]])])
                for i,name in enumerate(["GPT-6","GPT-5.6"],1)]
        snapshot = dict(documentId=5,candidates=rows)
        with patch.object(ai, "inspect", return_value=snapshot) as scan, patch.object(
                ai, "chat", side_effect=['{"ids":[9]}','{"ids":[1]}','{"ids":[1,2]}']) as chat:
            result = await self.detect("models")
        self.assertEqual(len(result["items"]),2)
        self.assertEqual(scan.await_count,4)
        prompts = [call.args[2]["messages"][0]["content"] for call in chat.await_args_list]
        self.assertNotIn("inMenu",prompts[0])
        self.assertIn("inMenu",prompts[1])
        self.assertIn("unknown ID",prompts[1])
        self.assertIn("Previous selected IDs: [1]",prompts[2])
        self.assertNotIn("#local",str(prompts))

    async def test_bounded_retries_and_no_resend_on_timeout(self):
        with closing(self.db.connect()) as db, db:
            db.execute("INSERT INTO verified_site_actions VALUES (?,?)", self.site)
        snapshot = dict(documentId=5,candidates=[dict(info=dict(id=1,type="open"),ref=["#menu"])])
        with patch.object(ai,"inspect",return_value=snapshot), patch.object(ai,"chat",return_value="{}") as chat:
            with self.assertRaisesRegex(ValueError,"ai_empty"):
                await self.detect("models")
            self.assertEqual(chat.await_count,3)
            chat.reset_mock()
            chat.side_effect = TimeoutError()
            with self.assertRaisesRegex(ValueError,"ai_timeout"):
                await self.detect("models")
            self.assertEqual(chat.await_count,1)

    async def test_waits_for_preload_without_repeating_click(self):
        from contextlib import asynccontextmanager
        @asynccontextmanager
        async def tab(*args, **kwargs):
            self.assertFalse(self.browser.operator_lock.locked())
            yield None, None

        await self.browser.operator_lock.acquire()
        asyncio.get_running_loop().call_later(.05, self.browser.operator_lock.release)
        with patch.object(ai, "configured_tab", tab), patch.object(ai, "command", new_callable=AsyncMock) as command:
            command.return_value = {"result":{"value":{"opened":True}}}
            result = await ai.inspect(self.browser, self.site[1], "models", [], 5, ["#open"])
            self.assertTrue(result["opened"])
            command.assert_awaited_once()
