"""Exercise the server's device API and WebSocket lifecycle on loopback."""

import asyncio
from contextlib import asynccontextmanager
import hmac
import json
import os
import re
import sqlite3
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import InvalidStatus

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from app import build_router
from config import Settings
from site_browser_actions import verify_chat

PASSWORD = "test-42"
SHARED = "shared-" + "s" * 32


class DeviceIntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch("connections.HEARTBEAT_INTERVAL", 0.1))
        with patch.dict(os.environ, {
            "SPOON2_SECRET": SHARED,
            "SPOON2_OPERATOR_KEY": "operator-" + "o" * 32,
            "SPOON2_PANEL_PASSWORD": PASSWORD,
            "SPOON2_EXTENSION_ORIGIN": "",
            "SPOON2_DEVICE_DB": str(Path(directory) / "devices.sqlite"),
        }):
            self.settings = Settings.from_env()
        router = build_router(self.settings)
        server = await self.enterAsyncContext(
            serve(router.websocket, "127.0.0.1", 0, process_request=router.request)
        )
        self.address = f"127.0.0.1:{server.sockets[0].getsockname()[1]}/spoon2"

    async def login(self, password=PASSWORD):
        def open_session():
            headers = {"Authorization": f"Bearer {password}", "X-Spoon2-Session": "open"}
            request = Request(f"http://{self.address}/api/panel-session", headers=headers)
            with urlopen(request, timeout=2) as response:
                cookie = response.headers["Set-Cookie"]
                for flag in ("HttpOnly", "Secure", "SameSite=Strict", "Max-Age=28800"):
                    self.assertIn(flag, cookie)
                return cookie.split(";", 1)[0]
        self.cookie = await asyncio.to_thread(open_session)

    async def list_devices(self, cookie=None):
        def read():
            headers = {"Cookie": self.cookie if cookie is None else cookie}
            request = Request(f"http://{self.address}/api/devices", headers=headers)
            with urlopen(request, timeout=2) as response:
                self.assertEqual(response.headers.get_all("Content-Type"), ["application/json"])
                self.assertTrue(response.headers["X-Trace-Id"])
                return json.load(response)
        return await asyncio.to_thread(read)

    async def manage(self, action, cookie=None, origin=None, scheme="https", **fields):
        headers = {"Cookie": self.cookie if cookie is None else cookie, "X-Forwarded-Proto": scheme}
        expected = "https://" + self.address.split("/", 1)[0]
        async with connect(f"ws://{self.address}/devices/ws", origin=origin or expected, additional_headers=headers,
                           open_timeout=2) as socket:
            await socket.send(json.dumps(dict(fields, action=action)))
            return json.loads(await asyncio.wait_for(socket.recv(), 2))

    async def authenticate(self, socket, key, **fields):
        challenge = json.loads(await asyncio.wait_for(socket.recv(), 2))
        self.assertEqual((challenge["type"], challenge["version"]), ("auth.challenge", 1))
        proof = hmac.digest(key.encode(), ("spoon2.v1:" + challenge["nonce"]).encode(), "sha256").hex()
        await socket.send(json.dumps(dict(fields, type="auth.response", proof=proof)))
        return json.loads(await asyncio.wait_for(socket.recv(), 2))

    async def test_admin_can_enroll_and_reveal_without_exposing_key_in_list(self):
        await self.login()
        device = await self.manage("add", name="  Office PC  ")
        self.assertRegex(device["id"], r"^[a-f0-9]{32}$")
        self.assertRegex(device["secret"], r"^[a-f0-9]{64}$")
        self.assertEqual(await self.manage("reveal", id=device["id"]), device)
        row, = (await self.list_devices())["devices"]
        self.assertEqual((row["id"], row["name"]), (device["id"], "Office PC"))
        self.assertFalse(row["online"])
        self.assertNotIn("secret", row)

    async def test_session_survives_reload_and_logout_revokes_it(self):
        with self.assertRaises(HTTPError) as rejected:
            await self.login("not the panel password")
        self.assertEqual(rejected.exception.code, 401)
        await self.login()
        self.assertEqual(await self.list_devices(), await self.list_devices())
        with self.assertRaises(InvalidStatus) as unauthenticated:
            await self.manage("delete", cookie="invalid=1", id="a" * 32)
        self.assertEqual(unauthenticated.exception.response.status_code, 401)
        with self.assertRaises(InvalidStatus) as foreign:
            await self.manage("add", origin="https://elsewhere.test", name="Denied")
        self.assertEqual(foreign.exception.response.status_code, 403)
        with self.assertRaises(InvalidStatus) as insecure:
            await self.manage("add", scheme="http", name="Denied")
        self.assertEqual(insecure.exception.response.status_code, 403)

        def logout():
            request = Request(f"http://{self.address}/api/panel-session",
                              headers={"Cookie": self.cookie, "X-Spoon2-Session": "close"})
            with urlopen(request, timeout=2) as response:
                self.assertIn("Max-Age=0", response.headers["Set-Cookie"])

        await asyncio.to_thread(logout)
        with self.assertRaises(HTTPError) as expired:
            await self.list_devices()
        self.assertEqual(expired.exception.code, 401)
        with self.assertRaises(InvalidStatus) as revoked:
            await self.manage("add", name="Denied")
        self.assertEqual(revoked.exception.response.status_code, 401)

    async def test_device_sites(self):
        await self.login()
        device = await self.manage("add", name="Preview")
        other = await self.manage("add", name="Other")
        fields = dict(id=device["id"], url="https://example.org/")
        self.assertEqual(await self.manage("site-test", **fields), {"error": "offline"})
        self.assertEqual(await self.manage("site-save", id=device["id"], url="file:///tmp"),
                         {"error": "invalid_url"})
        async with connect(f"ws://{self.address}/native/ws") as socket:
            await self.authenticate(socket, device["secret"], device_id=device["id"])
            self.assertEqual(await self.manage("site-test", id=other["id"], url=fields["url"]),
                             {"error": "offline"})
            task = asyncio.create_task(self.manage("site-test", **fields))
            command = json.loads(await asyncio.wait_for(socket.recv(), 2))
            self.assertEqual(command["method"], "Target.getTargets")
            await socket.send(json.dumps({"id": command["id"], "result": {"targetInfos": []}}))
            command = json.loads(await asyncio.wait_for(socket.recv(), 2))
            self.assertEqual(command["method"], "Target.createTarget")
            self.assertEqual(command["params"], {"url": fields["url"]})
            await socket.send(json.dumps({"id": command["id"], "result": {"targetId": "tab"}}))
            command = json.loads(await asyncio.wait_for(socket.recv(), 2))
            self.assertEqual(command["method"], "Target.activateTarget")
            await socket.send(json.dumps({"id": command["id"], "result": {}}))
            self.assertEqual(await task, {"opened": True})
        self.assertEqual(await self.manage("site-list", id=device["id"]), {"sites": []})
        for _ in range(2):
            self.assertEqual(await self.manage("site-save", **fields), {"sites": [fields["url"]]})
        self.assertEqual(await self.manage("site-list", id=other["id"]), {"sites": []})
        self.assertEqual(await self.manage("site-list", id=device["id"]), {"sites": [fields["url"]]})

    async def test_heartbeat_updates_presence_and_keeps_disconnected_device(self):
        await self.login()
        device = await self.manage("add", name="Office PC")
        endpoint = f"ws://{self.address}/native/ws"
        async with connect(endpoint) as unauthenticated:
            self.assertEqual(await self.authenticate(unauthenticated, SHARED, device_id=device["id"]),
                             {"type": "auth.error"})
        async with connect(endpoint) as socket:
            self.assertEqual(await self.authenticate(socket, device["secret"], device_id=device["id"]),
                             {"type": "auth.ok"})
            first, = (await self.list_devices())["devices"]
            self.assertTrue(first["online"])
            blocker = sqlite3.connect(self.settings.device_db)
            try:
                blocker.execute("BEGIN IMMEDIATE")
                await asyncio.sleep(.35)
                self.assertIsNone(socket.close_code)
                self.assertTrue((await self.list_devices())["devices"][0]["online"])
            finally:
                blocker.close()
            async with asyncio.timeout(3):
                while True:
                    row, = (await self.list_devices())["devices"]
                    if row["last_seen"] != first["last_seen"]:
                        break
                    await asyncio.sleep(0.02)

        async with asyncio.timeout(3):
            while True:
                offline, = (await self.list_devices())["devices"]
                if not offline["online"]:
                    break
                await asyncio.sleep(0.02)
        self.assertEqual(offline["id"], device["id"])
        self.assertIsNotNone(offline["last_seen"])
        stored, = build_router(self.settings).connections.connected_devices()
        self.assertEqual(stored, offline)

    async def test_legacy_extension_metrics_route_uses_authenticated_session(self):
        session = "110f51aa-5f28-45ca-939f-de9a70bf7300"
        operator = "operator-" + "o" * 32

        def read_metrics():
            request = Request(f"http://{self.address}/api/metrics/{session}",
                              headers={"Authorization": f"Bearer {operator}"})
            with urlopen(request, timeout=2) as response:
                return json.load(response)

        async with connect(f"ws://{self.address}/ws", origin="chrome-extension://" + "a" * 32) as socket:
            self.assertEqual(await self.authenticate(socket, SHARED), {"type": "auth.ok"})
            await socket.send(json.dumps(dict(type="session.opened", sessionId=session)))
            await socket.send(json.dumps(dict(type="ping")))
            self.assertEqual(json.loads(await socket.recv()), {"type": "pong"})
            response = asyncio.create_task(asyncio.to_thread(read_metrics))
            try:
                for method in ("Performance.enable", "Performance.getMetrics", "Performance.disable"):
                    command = json.loads(await asyncio.wait_for(socket.recv(), 2))
                    self.assertEqual((command["method"], command["sessionId"]), (method, session))
                    result = {"metrics": [{"name": "Nodes", "value": 2}]} if method.endswith("getMetrics") else {}
                    await socket.send(json.dumps(dict(type="response", id=command["id"], result=result)))
                self.assertEqual(await response, {"sessionId": session, "metrics": [{"name": "Nodes", "value": 2}]})
            finally:
                await asyncio.gather(response, return_exceptions=True)

    async def test_delete_disconnects_device_and_revokes_its_key(self):
        await self.login()
        device = await self.manage("add", name="Temporary PC")
        other = await self.manage("add", name="Other PC")
        endpoint = f"ws://{self.address}/native/ws"
        async with connect(endpoint) as socket:
            self.assertEqual(await self.authenticate(socket, device["secret"], device_id=device["id"]),
                             {"type": "auth.ok"})
            self.assertEqual(await self.manage("delete", id=device["id"]),
                             {"id": device["id"], "deleted": True})
            await asyncio.wait_for(socket.wait_closed(), 2)
            self.assertEqual(socket.close_code, 1008)
        row, = (await self.list_devices())["devices"]
        self.assertEqual(row["id"], other["id"])
        self.assertEqual(await self.manage("reveal", id=device["id"]), {"error": "unknown_device"})
        self.assertEqual(await self.manage("delete", id=device["id"]), {"error": "unknown_device"})
        async with connect(endpoint) as socket:
            self.assertEqual(await self.authenticate(socket, device["secret"], device_id=device["id"]),
                             {"type": "auth.error"})

    async def test_site_action_source_is_scoped_to_site_and_slot(self):
        await self.login()
        device = await self.manage("add", name="Action fixture")
        fields = {"id": device["id"], "url": "https://example.com/", "kind": "input-box"}
        code = "return document.querySelector('textarea');" + " " * 3000
        self.assertEqual(await self.manage("site-action-save", **fields, source=code), {"error": "unknown_site"})
        await self.manage("site-save", id=fields["id"], url=fields["url"])
        self.assertEqual(await self.manage("site-action-save", **fields, source=code), {"saved": True})
        self.assertEqual(await self.manage("site-action-get", **fields), {"source": code})
        self.assertEqual(await self.manage("site-action-get", **{**fields, "kind": "answer-box"}), {"source": ""})
        self.assertEqual(await self.manage("site-action-get", **{**fields, "kind": "other"}), {"error": "invalid_action"})
        self.assertEqual(await self.manage("site-action-save", **fields, source="a" * 16001), {"error": "invalid_source"})

    async def test_legacy_fastpass_editor_is_scoped_to_the_saved_input(self):
        from sites import FASTPASS_EDITOR
        await self.login()
        device = await self.manage("add", name="Project chat")
        project = "https://chats-ai.fastpass-panel.ir/g/example/project"
        old = r"div[aria-label=Ask\ ChatGPT]"
        for url, kind, css, expected in (
            (project, "input-box", old, FASTPASS_EDITOR),
            (project, "input-box", "#custom", "#custom"),
            (project, "answer-box", old, old),
            ("https://example.test/", "input-box", old, old),
        ):
            fields = dict(id=device["id"], url=url, kind=kind)
            await self.manage("site-save", id=device["id"], url=url)
            await self.manage("site-action-save", **fields, source="manual-only", selector=css)
            self.assertEqual((await self.manage("site-action-get", **fields))["selector"], expected)

    async def test_browser_action_checks_and_api_target_only_the_saved_tab(self):
        await self.login()
        device = await self.manage("add", name="Action tab")
        fields = {"id": device["id"], "url": "https://example.com/chat", "kind": "input-box"}
        await self.manage("site-save", id=fields["id"], url=fields["url"])
        await self.manage("site-action-save", **fields, source="manual-only", selector="#composer")
        self.assertEqual(await self.manage("site-action-get", **fields),
                         {"source": "manual-only", "selector": "#composer"})
        endpoint = f"ws://{self.address}/manage"
        request = {"type": "site.action", **fields, "message": "Hello", "selector": "#ignored"}

        async def operator():
            async with connect(endpoint, additional_headers={
                "Authorization": "Bearer operator-" + "o" * 32,
            }) as ws:
                await ws.send(json.dumps(request))
                return json.loads(await ws.recv())

        with self.assertRaises(InvalidStatus):
            async with connect(endpoint):
                self.fail("Unauthenticated operator connection accepted")
        async with connect(f"ws://{self.address}/native/ws") as browser:
            await self.authenticate(browser, device["secret"], device_id=device["id"])

            async def reply(method, result):
                message = json.loads(await asyncio.wait_for(browser.recv(), 2))
                self.assertEqual(message["method"], method)
                self.assertTrue(0 < message["id"] < 2**31)
                await browser.send(json.dumps({"id": message["id"], "result": result}))
                return message

            unrelated = {"type": "page", "url": "https://example.com/other", "targetId": "other"}
            task = asyncio.create_task(self.manage("site-action-check", **fields, selector="#draft"))
            await reply("Target.getTargets", {"targetInfos": [unrelated]})
            self.assertEqual(await task, {"error": "tab_missing"})

            for check in (True, False):
                task = asyncio.create_task(self.manage("site-action-check", **fields, selector="#draft")
                                           if check else operator())
                target = {"type": "page", "url": fields["url"], "targetId": "chosen"}
                await reply("Target.getTargets", {"targetInfos": [unrelated, target]})
                attached = await reply("Target.attachToTarget", {"sessionId": "action"})
                self.assertEqual(attached["params"]["targetId"], "chosen")
                executed = await reply("Runtime.evaluate", {"result": {"value": {"ok": True}}})
                expression = executed["params"]["expression"]
                self.assertIn('"check": ' + str(check).lower(), expression)
                self.assertIn('#draft' if check else '#composer', expression)
                self.assertNotIn("manual-only", expression)
                self.assertNotIn("#ignored", expression)
                await reply("Target.detachFromTarget", {})
                result = await task
                if check:
                    self.assertTrue(result["ok"])
                    self.assertIn("proof", result)
                else:
                    self.assertEqual(result, {"result": {"ok": True}})

    async def test_site_flow_requires_checks_for_current_selectors_and_saves_on_pass(self):
        await self.login()
        device = await self.manage("add", name="Flow fixture")
        fields = {"id": device["id"], "url": "https://example.com/chat"}
        selectors = {"input-box": "#input", "send-button": "#send", "answer-box": "#answer"}
        await self.manage("site-save", **fields)
        missing = await self.manage("site-flow-verify", **fields, selectors=selectors, proofs={})
        self.assertEqual(missing, {"error": "checks_required"})
        async with connect(f"ws://{self.address}/native/ws") as browser:
            await self.authenticate(browser, device["secret"], device_id=device["id"])
            with patch("sites.run_on_tab", AsyncMock(return_value={"ok": True})):
                proofs = {kind: (await self.manage("site-action-check", **fields, kind=kind,
                                                   selector=value))["proof"]
                          for kind, value in selectors.items()}
            changed = await self.manage("site-flow-verify", **fields,
                                        selectors={**selectors, "input-box": "#wrong"}, proofs=proofs)
            self.assertEqual(changed, {"error": "checks_required"})
            with patch("sites.verify_chat", AsyncMock(side_effect=ValueError("answer_not_verified"))):
                rejected = await self.manage("site-flow-verify", **fields, selectors=selectors, proofs=proofs)
                self.assertEqual(rejected, {"error": "answer_not_verified"})
            self.assertFalse((await self.manage("site-flow-get", **fields))["verified"])
            with patch("sites.verify_chat", AsyncMock()) as verify:
                self.assertEqual(await self.manage("site-flow-verify", **fields, selectors=selectors, proofs=proofs),
                                 {"verified": True})
                self.assertEqual(verify.await_args.args[1:], (fields["url"], selectors))
            self.assertEqual(await self.manage("site-flow-get", **fields), {"verified": True, "selectors": selectors})

    async def test_number_challenge_types_and_sends_once_and_requires_exact_reply(self):
        selectors = {"input-box": "#input", "send-button": "#send", "answer-box": "#answer"}
        called = []

        @asynccontextmanager
        async def tab(browser, url):
            yield object()

        answers = iter(("Previous answer", "The number is 123456", "123456"))

        async def run(_, fields, **options):
            called.append(fields)
            if fields["kind"] == "answer-box" and not fields.get("check"):
                return {"ok": True, "answer": next(answers)}
            return {"ok": True}

        with patch("site_browser_actions.configured_tab", tab), patch("site_browser_actions.evaluate", run), \
                patch("site_browser_actions.secrets.randbelow", return_value=23456), \
                patch("site_browser_actions.ANSWER_STABLE_SECONDS", 0):
            await verify_chat(object(), "https://example.test/chat", selectors)
        self.assertEqual([row["kind"] for row in called], [
            "input-box","answer-box","input-box","send-button","answer-box","answer-box"])
        self.assertTrue(called[0]["check"])
        sent = [row for row in called if row["kind"] == "send-button" and not row.get("check")]
        self.assertEqual(len(sent), 1)
        self.assertEqual(called[2]["message"], "Reply with exactly the number below and nothing else.\n\n123456")
        self.assertEqual(sent[0]["message"],called[2]["message"])
        self.assertEqual(sent[0]["composer"],selectors["input-box"])

    async def test_learning_returns_checked_selectors_without_saving_them(self):
        await self.login()
        device = await self.manage("add", name="Learn fixture")
        fields = {"id": device["id"], "url": "https://example.test/learn"}
        self.assertEqual(await self.manage("site-flow-learn", **fields), {"error": "unknown_site"})
        await self.manage("site-save", **fields)
        async with connect(f"ws://{self.address}/native/ws") as browser:
            await self.authenticate(browser, device["secret"], device_id=device["id"])
            with patch("sites.learn_chat", AsyncMock(return_value={"input-box": "#input"})):
                result = await self.manage("site-flow-learn", **fields)
            self.assertEqual(result["selectors"], {"input-box": "#input"})
            self.assertEqual(list(result["proofs"]), ["input-box"])
            self.assertFalse((await self.manage("site-flow-get", **fields))["verified"])
            self.assertEqual((await self.manage("site-flow-get", **fields))["selectors"]["input-box"], "")

    async def test_auto_detect_opens_site_reports_ready_and_saves_all_selectors(self):
        await self.login()
        device = await self.manage("add", name="Auto detect fixture")
        fields = {"id": device["id"], "url": "https://example.test/chat"}
        selectors = {"input-box": "#input", "send-button": "#send", "answer-box": "#answer"}
        await self.manage("site-save", **fields)
        headers = {"Cookie": self.cookie, "X-Forwarded-Proto": "https"}
        origin = "https://" + self.address.split("/", 1)[0]
        async with connect(f"ws://{self.address}/native/ws") as browser, connect(
            f"ws://{self.address}/devices/ws", origin=origin, additional_headers=headers
        ) as panel:
            await self.authenticate(browser, device["secret"], device_id=device["id"])
            await panel.send(json.dumps({**fields, "action": "site-flow-learn"}))

            async def reply(method, result):
                message = json.loads(await asyncio.wait_for(browser.recv(), 2))
                self.assertEqual(message["method"], method)
                await browser.send(json.dumps({"id": message["id"], "result": result}))
                return message["params"]

            await reply("Target.getTargets", {"targetInfos": []})
            opened = await reply("Target.createTarget", {"targetId": "new"})
            self.assertEqual(opened["url"], fields["url"])
            await reply("Target.activateTarget", {})
            await reply("Target.attachToTarget", {"sessionId": "session"})
            await reply("Runtime.evaluate", {"result": {"value": True}})
            self.assertEqual(json.loads(await asyncio.wait_for(panel.recv(), 2)), {"progress": "auto_detect_ready"})
            await reply("Runtime.evaluate", {"result": {"value": {"selectors": selectors}}})
            await reply("Runtime.evaluate", {"result": {}})
            # Send can disappear immediately after the user clicks it.
            for kind in ("input-box", "answer-box"):
                check = await reply("Runtime.evaluate", {"result": {"value": {"ok": True}}})
                self.assertIn(json.dumps(selectors[kind]),check["expression"])
            await reply("Target.detachFromTarget", {})
            result = json.loads(await asyncio.wait_for(panel.recv(), 2))
            self.assertEqual(result["selectors"], selectors)
            self.assertEqual(set(result["proofs"]), set(selectors))
            self.assertTrue(result["saved"])
            self.assertFalse(result["verified"])
            self.assertEqual(await self.manage("site-flow-get", **fields), {"verified": False, "selectors": selectors})

            moved = {"type": "page", "url": "https://example.test/chat/conversation", "targetId": "new"}
            original = {"type": "page", "url": fields["url"], "targetId": "different-tab"}
            task = asyncio.create_task(self.manage("site-action-check", **fields, kind="input-box", selector="#input"))
            await reply("Target.getTargets", {"targetInfos": [original, moved]})
            params = await reply("Target.attachToTarget", {"sessionId": "reused"})
            self.assertEqual(params["targetId"], "new")
            await reply("Runtime.evaluate", {"result": {"value": {"ok": True}}})
            await reply("Target.detachFromTarget", {})
            self.assertTrue((await task)["ok"])

            moved["url"] = "https://different.test/chat"
            task = asyncio.create_task(self.manage("site-action-check", **fields, kind="input-box", selector="#input"))
            await reply("Target.getTargets", {"targetInfos": [original, moved]})
            self.assertEqual(await task, {"error": "wrong_tab"})

    async def test_site_log_limit_scope_and_redaction(self):
        await self.login()
        device = await self.manage("add", name="Logs")
        first = {"id":device["id"], "url":"https://example.test/"}
        second = dict(first, url="https://other.test/")
        for site in [first, second]:
            await self.manage("site-save", **site)
        for i in range(51):
            await self.manage("choice-save", **first, kind="thinking", items=[
                {"name":f"private-{i}", "steps":[["#private"]]}])
        await self.manage("choice-test", **first, kind="thinking", steps=[["#private"]])
        data = await self.manage("site-logs", **first)
        self.assertEqual(len(data["logs"]), 50)
        self.assertEqual(data["logs"][0]["outcome"], "offline")
        self.assertEqual(data["logs"][0]["kind"], "thinking")
        self.assertNotIn("private", json.dumps(data))
        self.assertEqual(await self.manage("site-logs", **first), data)
        self.assertEqual(len((await self.manage("site-logs", **second))["logs"]), 1)

    async def test_menu_choices(self):
        await self.login()
        device = await self.manage("add", name="Menus")
        site = {"id":device["id"], "url":"https://example.test/"}
        await self.manage("site-save", **site)
        model = dict(site, kind="models")
        item = {"name":"Mini", "steps":[["#open"], ["[role=option]", "Mini"]]}
        self.assertEqual(await self.manage("choice-save", **model, items=[item]), {"items":[item]})
        self.assertEqual(await self.manage("choice-list", **site, kind="thinking"), {"items":[]})
        for name, error in [("Default","reserved_name"), ("mini","duplicate_choice")]:
            result = await self.manage("choice-save", **model, items=[dict(item, name=name)])
            self.assertEqual(result["error"], error)
        invalid = dict(item, steps="alert(1)")
        self.assertEqual(await self.manage("choice-save", **model, items=[invalid], previous="Mini"),
                         {"error":"invalid_steps"})
        self.assertEqual(await self.manage("choice-list", **model), {"items":[item]})
        renamed = dict(item, name="Lite")
        self.assertEqual(await self.manage("choice-save", **model, items=[renamed], previous="Mini"),
                         {"items":[renamed]})
        self.assertEqual(await self.manage("choice-delete", **model, name="Lite"), {"items":[]})

    async def test_system_rules_and_offline(self):
        await self.login()
        device = await self.manage("add", name="Built-ins")
        fields = {"id":device["id"], "url":"https://example.test/"}
        await self.manage("site-save", **fields)
        state = await self.manage("rule-list", **fields)
        self.assertEqual([x["code"] for x in state["system"]], ["no_reply","site_unavailable","device_offline"])
        self.assertFalse(state["rules"])
        self.assertFalse(state["errors"])
        self.assertEqual(await self.manage("rule-system-save", **fields, code="device_offline", reaction="reload"),
                         {"error":"invalid_reaction"})
        await self.manage("rule-system-save", **fields, code="no_reply", reaction="reload")
        self.assertEqual((await self.manage("rule-list", **fields))["rules"][0]["reaction"], "reload")
        await self.manage("rule-system-save", **fields, code="device_offline", reaction="report")
        await self.manage("error-save", **fields, code="no_reply", selector=".alert")
        await self.manage("rule-save", **fields, code="no_reply", reaction="report")
        order = ["css:no_reply", "system:device_offline", "system:no_reply"]
        for invalid in [order[:-1], order[:2] + [order[0]], ["bad", *order[1:]]]:
            self.assertEqual(await self.manage("rule-order", **fields, order=invalid), {"error":"invalid_order"})
        await self.manage("rule-order", **fields, order=order)
        state = await self.manage("rule-list", **fields)
        self.assertEqual([r["code"] for r in state["rules"]], ["no_reply","device_offline","no_reply"])
        self.assertFalse(state["rules"][0].get("system"))
        result = await self.manage("site-action-check", **fields, kind="input-box", selector="#chat")
        self.assertEqual(result["rule"], {"code":"device_offline","outcome":"reported"})
        await self.manage("rule-delete", **fields, code="device_offline", system=True)
        self.assertEqual(await self.manage("site-action-check", **fields, kind="input-box", selector="#chat"),
                         {"error":"offline"})

    async def test_no_reply_and_site_failures(self):
        from connections import NativeBrowser
        from site_browser_actions import evaluate, run_on_tab
        from site_rules import RuleHit
        url = "https://example.test/"
        browser = NativeBrowser(None)
        browser.action_tabs[url] = "target"
        settings = {"no_reply":"report", "site_unavailable":"report"}
        with patch("site_browser_actions.command", AsyncMock(return_value={"result":{"value":{"unavailable":True}}})):
            with self.assertRaises(RuleHit) as hit:
                await evaluate((None,"s"), {"url":url}, browser=browser, system=settings)
            self.assertEqual(hit.exception.details["code"], "site_unavailable")

        @asynccontextmanager
        async def tab(*args):
            yield None, "s"

        async def response(_, fields, **kwargs):
            return {"ok": True, "answer": "old"}

        with patch("site_browser_actions.configured_tab", tab), patch("site_browser_actions.evaluate", response), \
                patch("site_browser_actions.REPLY_TIMEOUT", 0):
            await run_on_tab(browser, {"url":url,"kind":"send-button","check":False}, system=settings, answer_selector=".reply")
            with self.assertRaises(RuleHit) as hit:
                await run_on_tab(browser, {"url":url,"kind":"answer-box","check":False}, system=settings)
            self.assertEqual(hit.exception.details["code"], "no_reply")
            self.assertFalse(browser.pending_replies)
            with self.assertRaises(RuleHit) as hit:
                await verify_chat(browser, url, {"input-box":"a","send-button":"b","answer-box":"c"}, system=settings)
            self.assertEqual(hit.exception.details["code"], "no_reply")

    async def test_rule_admin(self):
        await self.login()
        device = await self.manage("add", name="Rules")
        fields = {"id": device["id"], "url": "https://example.test/"}
        error = {"code": "E_42", "selector": ".error"}
        rule = {"code": "E_42", "reaction": "report"}
        self.assertEqual(await self.manage("error-save", **fields, **error), {"error": "unknown_site"})
        await self.manage("site-save", **fields)
        self.assertEqual(await self.manage("rule-save", **fields, **rule), {"error": "unknown_error"})
        self.assertEqual(await self.manage("error-save", **fields, **error), {"errors":[error], "rules":[]})
        self.assertEqual(await self.manage("error-save", **fields, **error), {"error": "duplicate_code"})
        self.assertEqual(await self.manage("rule-save", **fields, **rule), {"errors":[error], "rules":[rule]})
        self.assertEqual(await self.manage("rule-save", **fields, **rule), {"error": "duplicate_rule"})
        other = dict(fields, url=fields["url"] + "other")
        await self.manage("site-save", **other)
        state = await self.manage("rule-list", **other)
        self.assertFalse(state["errors"] or state["rules"])
        for key, value in (("code", " "), ("selector", "")):
            result = await self.manage("error-save", **fields, **dict(error, **{key: value}))
            self.assertEqual(result["error"], "invalid_" + key)
        renamed = {"code":"خطای شبکه", "selector":".offline"}
        rule["code"] = renamed["code"]
        self.assertEqual(await self.manage("error-save", **fields, **renamed, previous="E_42"),
                         {"errors":[renamed], "rules":[rule]})
        self.assertEqual(await self.manage("error-delete", **fields, code=renamed["code"]), {"error":"linked_rule"})
        rule["reaction"] = "sign_out"
        self.assertEqual(await self.manage("rule-save", **fields, **rule, edit=True),
                         {"error": "confirmation_required"})
        self.assertEqual(await self.manage("rule-save", **fields, **rule, edit=True, confirmSignOut=True),
                         {"errors":[renamed], "rules":[rule]})
        self.assertEqual(await self.manage("rule-delete", **fields, code=renamed["code"]),
                         {"errors":[renamed], "rules":[]})
        await self.manage("rule-save", **fields, code=renamed["code"], reaction="reload")
        self.assertEqual(await self.manage("error-delete", **fields, code=renamed["code"], cascade=True),
                         {"errors":[], "rules":[]})

    async def test_split_saved_error_rules(self):
        import sqlite3
        from site_rules import install_rules, read_rules, read_config
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE sites(device_id, url, PRIMARY KEY(device_id,url));
            INSERT INTO sites VALUES ('d','u');
            CREATE TABLE site_rules(device_id,url,code,selector,reaction);
            INSERT INTO site_rules VALUES ('d','u','code','.error','reload');
        """)
        install_rules(db)
        install_rules(db)
        self.assertEqual(read_rules(db, ("d","u")), [{"code":"code","selector":".error","reaction":"reload"}])
        db.execute("DELETE FROM sites")
        self.assertEqual(read_config(db, ("d","u")), {"errors":[],"rules":[]})

    async def test_rule_cooldown_and_no_send(self):
        from connections import NativeBrowser
        from site_browser_actions import evaluate
        from site_rules import RuleHit
        url = "https://example.test/"
        browser = NativeBrowser(None)
        browser.action_tabs[url] = "test"
        rules = [{"code": "E_42", "selector": ".error", "reaction": "reload"}]
        with patch("site_browser_actions.command", AsyncMock(return_value={"result": {"value": {"hit": 0}}})), \
                patch("site_rules.command", AsyncMock(return_value={"result": {"value": True}})) as reload:
            for outcome in ("reload", "cooldown"):
                with self.assertRaises(RuleHit) as hit:
                    await evaluate((None, "s"), {"url": url, "kind": "send-button"}, browser=browser, rules=rules)
                self.assertEqual(hit.exception.details, {"code": "E_42", "outcome": outcome})
            reload.assert_awaited_once()

    async def test_brand_asset_serves_png(self):
        def read():
            with urlopen(f"http://{self.address}/panel/assets/spoon2.png", timeout=2) as response:
                self.assertEqual(response.headers.get_all("Content-Type"), ["image/png"])
                data = response.read()
                self.assertEqual(int(response.headers["Content-Length"]), len(data))
                self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        await asyncio.to_thread(read)

    async def test_panel_serves_revisioned_assets_without_cache(self):
        def read():
            base = f"http://{self.address}/panel/"
            with urlopen(base, timeout=2) as response:
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                html = response.read().decode()
            asset = re.search(r'src="(v-[a-f0-9]{16}/shared/app/app.js)"', html)
            self.assertIsNotNone(asset)
            with urlopen(base + asset[1], timeout=2) as response:
                self.assertIn(b"panelPage", response.read())
        await asyncio.to_thread(read)
