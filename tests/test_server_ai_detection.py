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
