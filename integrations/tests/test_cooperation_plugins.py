"""Real SDK decorators/capabilities plus loopback HTTP bridge contract checks.

Install test dependencies: pip install maibot-plugin-sdk==2.23.0 aiohttp
The RPC peer is a deterministic MaiBot Host fixture, not an SDK replacement.
No test contacts QQ or a live model provider.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Optional
from unittest.mock import patch

import ast
import asyncio
import base64
import importlib.util
import hashlib
import json
import socket
import sys
import tempfile
import unittest
import logging

from aiohttp import web
from maibot_sdk import PluginContext
from maibot_sdk.components import collect_components

import aiohttp

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("qpet_maibot_test_plugin", ROOT / "integrations/maibot-qpet-bridge/plugin.py")
PLUGIN = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PLUGIN
SPEC.loader.exec_module(PLUGIN)
TOKEN = "test-cooperation-token-0123456789abcdef"


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def trusted_payload(arguments: dict[str, Any], stream: str) -> dict[str, Any]:
    """Execute the exact vendored context builders without booting the LLM host."""
    source = ROOT / "vendor/maibot/src/plugin_runtime/component_query.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    cls = next(x for x in tree.body if isinstance(x, ast.ClassDef) and x.name == "ComponentQueryService")
    methods = [x for x in cls.body if isinstance(x, ast.FunctionDef) and x.name in {
        "_build_tool_context_payload", "_build_tool_invocation_payload"}]
    isolated = ast.Module(body=[ast.ClassDef(name="ComponentQueryService", bases=[], keywords=[], body=methods, decorator_list=[])], type_ignores=[])
    ast.fix_missing_locations(isolated)
    values = {"Any": Any, "Dict": Dict, "Optional": Optional, "ToolInvocation": SimpleNamespace, "ToolExecutionContext": SimpleNamespace}
    exec(compile(isolated, str(source), "exec"), values)
    invocation = SimpleNamespace(tool_name="qpet_lookup", arguments=arguments, call_id="tool-123", stream_id="", reasoning="")
    context = SimpleNamespace(stream_id=stream, session_id=stream, group_id="12001", user_id="22201", platform="qq", metadata={}, reasoning="")
    return values["ComponentQueryService"]._build_tool_invocation_payload(invocation, context)


class PluginContractTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.rpc_calls: list[tuple[str, dict[str, Any]]] = []
        self.qpet_calls: list[tuple[str, dict[str, Any]]] = []
        self.route_accepted = True
        self.delivery_status = "sent"
        self.delivery_message_id: int | None = 812345
        self.delivery_receipts: list[dict[str, Any]] | None = None
        self.delivery_progress: dict[str, Any] = {}
        self.host_bytes = b"Host-owned attachment fixture"
        self.host_etag = '"' + hashlib.sha256(self.host_bytes).hexdigest() + '"'
        self.host_redirect = False
        self.host_chunked = False
        self.host_requests = 0
        self.unexpected_requests = 0
        self.qpet_app = web.Application()
        self.qpet_app.router.add_post("/bridge/v1/{operation:.*}", self.qpet)
        self.qpet_app.router.add_get("/api/files/bots/{bot}/transfers/{ticket}", self.host_file)
        self.qpet_app.router.add_get("/private", self.unexpected_file)
        self.qpet_runner = web.AppRunner(self.qpet_app, access_log=None)
        await self.qpet_runner.setup()
        site = web.TCPSite(self.qpet_runner, "127.0.0.1", 0)
        await site.start()
        qpet_port = site._server.sockets[0].getsockname()[1]
        self.config = {"qq": {"enabled": True, "botQQ": "90001", "ownerQQ": "22201"},
            "ports": {"qpetBridge": qpet_port, "maiBridge": free_port(), "maibotWeb": qpet_port},
            "cooperation": {"enabled": True, "dialogueAgent": "maibot", "toolAgent": "astrbot", "bridgeToken": TOKEN,
                "botQQ": "90001", "ownerQQ": "22201", "groups": ["12001"]}}
        self.config_file = Path(self.tmp.name) / "suite.json"
        self.write_config()
        self.env = patch.dict("os.environ", {"Q_PET_SUITE_CONFIG": str(self.config_file)})
        self.env.start()
        self.plugin = PLUGIN.create_plugin()
        self.plugin._set_context(PluginContext("qpet.cooperation-bridge", rpc_call=self.rpc))
        await self.plugin.on_load()
        for _ in range(300):
            if self.plugin.ready:
                break
            await asyncio.sleep(0.01)
        self.assertTrue(self.plugin.ready, self.plugin.status)
        self.client = aiohttp.ClientSession()
        self.url = f"http://127.0.0.1:{self.config['ports']['maiBridge']}/bridge/v1/events"

    def write_config(self) -> None:
        self.config_file.write_text(json.dumps(self.config), encoding="utf-8")

    async def asyncTearDown(self) -> None:
        await self.client.close()
        await self.plugin.on_unload()
        await self.qpet_runner.cleanup()
        self.env.stop()
        self.tmp.cleanup()

    async def rpc(self, method: str, plugin_id: str, payload: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        self.assertEqual(plugin_id, "qpet.cooperation-bridge")
        self.rpc_calls.append((method, payload))
        if method == "host.update_message_gateway_state":
            return {"accepted": True}
        if method == "host.route_message":
            return {"accepted": self.route_accepted}
        if method == "cap.call" and payload["capability"] == "chat.open_session":
            args = payload["args"]
            return {"success": True, "session_id": "actual-host-stream-" + (args["group_id"] or args["user_id"])}
        if method == "cap.call" and payload["capability"] == "maisaka.proactive.trigger":
            return {"success": True, "task_id": "host-proactive-1"}
        raise AssertionError((method, payload))

    async def qpet(self, request: web.Request) -> web.Response:
        self.assertEqual(request.headers.get("Authorization"), "Bearer " + TOKEN)
        body = await request.json()
        self.assertEqual(body["protocol"], PLUGIN.PROTOCOL)
        path = request.match_info["operation"]
        self.qpet_calls.append((path, body))
        if path == "handshake":
            return web.json_response({"ok": True, "protocol": PLUGIN.PROTOCOL})
        if path == "streams/bind":
            return web.json_response({"ok": True})
        if path == "deliveries":
            return web.json_response({"status": self.delivery_status,
                "qqMessageId": self.delivery_message_id if self.delivery_status == "sent" else None,
                "receipts": self.delivery_receipts, **self.delivery_progress})
        if path == "tools/astrbot":
            # Deliberately chunk the JSON: the client must consume the entire
            # bounded response rather than assuming StreamReader.read(n) is full.
            response = web.StreamResponse(headers={"Content-Type": "application/json"})
            await response.prepare(request)
            await response.write(b'{"ok":true,"content":')
            await asyncio.sleep(0.001)
            await response.write(b'"AstrBot tool result"}')
            await response.write_eof()
            return response
        raise AssertionError(path)

    async def host_file(self, request: web.Request) -> web.Response:
        self.assertNotIn("Authorization", request.headers)
        self.host_requests += 1
        if self.host_redirect:
            raise web.HTTPFound("/private")
        if self.host_chunked:
            response = web.StreamResponse(headers={"ETag": self.host_etag})
            await response.prepare(request)
            await response.write(self.host_bytes)
            await response.write_eof()
            return response
        return web.Response(body=self.host_bytes, headers={"ETag": self.host_etag})

    async def unexpected_file(self, request: web.Request) -> web.Response:
        self.unexpected_requests += 1
        return web.Response(body=b"not an attachment")

    def host_file_message(self, **changes: Any) -> dict[str, Any]:
        data = {"file_ref": "a" * 32, "name": "../report.txt", "size": str(len(self.host_bytes)),
            "url": f"http://127.0.0.1:{self.config['ports']['maibotWeb']}/api/files/bots/fixture-bot/transfers/" + "t" * 43}
        data.update(changes)
        return {"session_id": "actual-host-stream-12001", "message_id": "mai-host-file", "raw_message": [{"type": "file", "data": data}]}

    def event(self, **changes: Any) -> dict[str, Any]:
        value = {"protocol": PLUGIN.PROTOCOL, "type": "message", "taskId": "event-123", "messageId": "onebot-123",
            "scope": {"kind": "group", "id": "12001", "botQQ": "90001"},
            "sender": {"qq": "22201", "nickname": "Owner"}, "text": "hello", "addressed": True,
            "timestamp": 1795940000, "segments": [{"type": "text", "data": {"text": "hello"}}]}
        value.update(changes)
        return value

    async def post(self, event: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        async with self.client.post(self.url, json=event, headers={"Authorization": "Bearer " + TOKEN}) as response:
            return response.status, await response.json()

    async def test_sdk_registers_real_duplex_gateways_and_query_only_tool(self) -> None:
        # Execute the official Host contract check too: the SDK base alone does
        # not reject a missing mandatory on_config_update lifecycle override.
        source = ROOT / "vendor/maibot/src/plugin_runtime/runner/plugin_loader.py"
        tree = ast.parse(source.read_text(encoding="utf-8-sig"))
        cls = next(x for x in tree.body if isinstance(x, ast.ClassDef) and x.name == "PluginLoader")
        method = next(x for x in cls.body if isinstance(x, ast.FunctionDef) and x.name == "_validate_sdk_plugin_contract")
        isolated = ast.Module(body=[ast.ClassDef(name="PluginLoader", bases=[], keywords=[], body=[method], decorator_list=[])], type_ignores=[])
        ast.fix_missing_locations(isolated)
        values = {"Any": Any}
        exec(compile(isolated, str(source), "exec"), values)
        values["PluginLoader"]._validate_sdk_plugin_contract("qpet.cooperation-bridge", self.plugin)
        components = {item["name"]: item for item in collect_components(type(self.plugin))}
        for gateway in (PLUGIN.QQ_GATEWAY, PLUGIN.DESKTOP_GATEWAY):
            self.assertEqual(components[gateway]["type"], "MESSAGE_GATEWAY")
            self.assertEqual(components[gateway]["metadata"]["route_type"], "duplex")
        schema = components["qpet_lookup"]["metadata"]["parameters_raw"]
        self.assertEqual(set(schema["properties"]), {"query"})
        self.assertEqual(schema["required"], ["query"])

    async def test_http_authentication_rejects_fake_header_and_browser_origin(self) -> None:
        async with self.client.post(self.url, json=self.event(), headers={"X-Q-Pet-Bridge": "companion"}) as response:
            self.assertEqual(response.status, 401)
        async with self.client.post(self.url, json=self.event(), headers={"Authorization": "Bearer " + TOKEN, "Origin": "https://example.test"}) as response:
            self.assertEqual(response.status, 401)

    async def test_real_sdk_routes_message_to_actual_session_without_fake_send_receipt(self) -> None:
        status, result = await self.post(self.event())
        self.assertEqual(status, 200)
        self.assertTrue(result["accepted"])
        route = [x for method, x in self.rpc_calls if method == "host.route_message"][0]
        self.assertEqual(route["message"]["session_id"], "actual-host-stream-12001")
        self.assertEqual(route["message"]["scope"], PLUGIN.ROUTE_SCOPE)
        self.assertEqual(route["message"]["raw_message"][0], {"type": "text", "data": "hello"})
        self.assertEqual(route["dedupe_key"], "event-123")
        self.assertFalse(any(path == "deliveries" for path, _ in self.qpet_calls))

    async def test_event_duplicate_and_changed_payload(self) -> None:
        self.assertTrue((await self.post(self.event()))[1]["accepted"])
        self.assertTrue((await self.post(self.event()))[1]["accepted"])
        self.assertEqual(sum(method == "host.route_message" for method, _ in self.rpc_calls), 1)
        self.assertEqual((await self.post(self.event(text="changed")))[0], 400)

    async def test_host_rejection_is_not_accepted(self) -> None:
        self.route_accepted = False
        _, result = await self.post(self.event())
        self.assertFalse(result["accepted"])

    async def test_scope_and_account_are_checked_against_private_config(self) -> None:
        for scope in ({"kind": "group", "id": "99999", "botQQ": "90001"},
                      {"kind": "group", "id": "12001", "botQQ": "different-bot"},
                      {"kind": "private", "id": "99999", "botQQ": "90001"}):
            self.assertEqual((await self.post(self.event(scope=scope)))[0], 400)
        self.assertFalse(any(method == "host.route_message" for method, _ in self.rpc_calls))

    async def test_desktop_works_without_qq_credentials(self) -> None:
        self.config["qq"].update(enabled=False, botQQ="", ownerQQ="")
        self.config["cooperation"].update(botQQ="", ownerQQ="", groups=[])
        self.write_config()
        _, result = await self.post(self.event(scope={"kind": "desktop", "id": "desktop", "botQQ": "qpet"}, sender={"qq": "你", "nickname": "本人"}))
        self.assertTrue(result["accepted"])
        route = [x for method, x in self.rpc_calls if method == "host.route_message"][0]
        self.assertEqual(route["gateway_name"], PLUGIN.DESKTOP_GATEWAY)
        self.assertEqual(route["message"]["platform"], "qpet_desktop")
        self.assertEqual(route["message"]["message_info"]["user_info"]["user_id"], "desktop")
        self.assertEqual(route["message"]["message_info"]["user_info"]["user_nickname"], "本人")

    async def test_proactive_uses_host_proactive_api_instead_of_fabricated_user_message(self) -> None:
        _, result = await self.post(self.event(type="proactive"))
        self.assertTrue(result["accepted"])
        proactive = [x for method, x in self.rpc_calls if method == "cap.call" and x["capability"] == "maisaka.proactive.trigger"]
        self.assertEqual(proactive[0]["args"]["stream_id"], "actual-host-stream-12001")
        self.assertFalse(any(method == "host.route_message" for method, _ in self.rpc_calls))

    async def test_gateway_waits_for_actual_receipt_and_echoes_platform_id(self) -> None:
        message = {"session_id": "actual-host-stream-12001", "message_id": "mai-output-12", "raw_message": [{"type": "text", "data": "reply"}]}
        result = await self.plugin.send_qq(message, {"scope": PLUGIN.ROUTE_SCOPE})
        self.assertTrue(result["success"])
        self.assertEqual(result["external_message_id"], "812345")
        callback = result["metadata"]["adapter_callbacks"][0]
        self.assertEqual(callback["payload"]["content"]["actual_id"], "812345")
        payload = [body for path, body in self.qpet_calls if path == "deliveries"][-1]
        self.assertNotIn("status", payload)
        self.assertNotIn("qqMessageId", payload)
        self.assertEqual(payload["segments"][0]["data"]["text"], "reply")

    async def test_gateway_does_not_claim_success_for_unknown_receipt(self) -> None:
        self.delivery_status = "uncertain"
        result = await self.plugin.send_qq({"session_id": "actual-host-stream-12001", "message_id": "mai-output-13", "raw_message": [{"type": "text", "data": "reply"}]}, {"scope": PLUGIN.ROUTE_SCOPE})
        self.assertFalse(result["success"])
        self.assertNotIn("external_message_id", result)

    async def test_file_components_preserve_bytes_names_and_public_urls(self) -> None:
        encoded = base64.b64encode(b"ordinary document").decode()
        raw = [
            {"type": "file", "data": {"name": r"C:\private\report.txt"}, "binary_data_base64": encoded},
            {"type": "file", "data": {"name": "../second.csv", "base64": encoded}},
            {"type": "file", "data": {"name": "third.bin", "file": "base64://" + encoded}},
            {"type": "fileurl", "data": {"name": "public.pdf", "url": "https://example.com/report.pdf"}},
            {"type": "fileurl", "data": "https://example.com/report.csv", "name": "last.csv"},
        ]
        result = PLUGIN.outgoing_segments(raw)
        self.assertEqual([item["data"]["name"] for item in result], ["report.txt", "second.csv", "third.bin", "public.pdf", "last.csv"])
        self.assertTrue(all(item["data"]["file"] == "base64://" + encoded for item in result[:3]))
        self.assertEqual(result[3]["data"]["file"], "https://example.com/report.pdf")

    async def test_file_components_reject_paths_invalid_payloads_and_limits(self) -> None:
        for source in (r"C:\private\secret.txt", "../secret.txt", "file:///private.txt", "http://127.0.0.1/private",
                       "http://10.0.0.1/private", "http://[::1]/private", "http://localhost/private", "https://user:secret@example.com/private"):
            with self.subTest(source=source), self.assertRaises(ValueError):
                PLUGIN.outgoing_segments([{"type": "file", "data": {"url": source, "name": "report.txt"}}])
        for encoded in ("", "not base64!", base64.b64encode(bytes(PLUGIN.MAX_MEDIA + 1)).decode()):
            with self.assertRaises(ValueError):
                PLUGIN.outgoing_segments([{"type": "file", "binary_data_base64": encoded}])
        with self.assertRaises(ValueError):
            PLUGIN.outgoing_segments([
                {"type": "file", "binary_data_base64": base64.b64encode(bytes(3 * 1024 * 1024)).decode()},
                {"type": "image", "binary_data_base64": base64.b64encode(bytes(2 * 1024 * 1024 + 1)).decode()},
            ])
        with self.assertRaises(ValueError):
            PLUGIN.outgoing_segments([{"type": "fileurl", "data": "https://example.com/a"}] * 65)

    async def test_gateway_file_receipt_preserves_file_id_without_faking_message_id(self) -> None:
        self.delivery_message_id = None
        self.delivery_receipts = [{"action": "upload_group_file", "status": "sent", "fileId": "/real-file-id", "name": "report.txt"}]
        message = {"session_id": "actual-host-stream-12001", "message_id": "mai-file-only",
            "raw_message": [{"type": "file", "data": {"name": "report.txt", "base64": base64.b64encode(b"report").decode()}}]}
        result = await self.plugin.send_qq(message, {"scope": PLUGIN.ROUTE_SCOPE})
        self.assertTrue(result["success"])
        self.assertIsNone(result["external_message_id"])
        self.assertEqual(result["metadata"]["adapter_callbacks"], [])
        self.assertEqual(result["metadata"]["qpet_receipts"], self.delivery_receipts)
        self.assertEqual(result["metadata"]["qq_file_receipts"], self.delivery_receipts)
        body = [body for path, body in self.qpet_calls if path == "deliveries"][-1]
        self.assertNotIn("receipts", body)
        self.assertNotIn("qqMessageId", body)
        self.delivery_receipts = [{"action": "upload_group_file", "status": "sent"}]
        self.assertFalse((await self.plugin.send_qq(message, {"scope": PLUGIN.ROUTE_SCOPE}))["success"])
        self.delivery_status = "uncertain"
        self.assertFalse((await self.plugin.send_qq(message, {"scope": PLUGIN.ROUTE_SCOPE}))["success"])

    async def test_file_partial_delivery_retains_progress_without_a_fake_echo(self) -> None:
        self.delivery_status = "uncertain"
        self.delivery_message_id = None
        confirmed = {"action": "upload_group_file", "status": "sent", "fileId": "confirmed-first-file", "name": "report.txt"}
        self.delivery_receipts = [confirmed, {"action": "send_group_msg", "status": "unknown"}]
        self.delivery_progress = {"fileReceipts": [confirmed], "completedActions": 1, "totalActions": 3}
        result = await self.plugin.send_qq({"session_id": "actual-host-stream-12001", "message_id": "partial-file",
            "raw_message": [{"type": "file", "data": {"base64": base64.b64encode(b"fixture").decode()}},
                            {"type": "text", "data": "caption"},
                            {"type": "file", "data": {"base64": base64.b64encode(b"later").decode()}}]}, {"scope": PLUGIN.ROUTE_SCOPE})
        self.assertFalse(result["success"])
        self.assertNotIn("external_message_id", result)
        self.assertEqual(result["metadata"]["qpet_receipts"], self.delivery_receipts)
        self.assertEqual(result["metadata"]["qq_file_receipts"], [confirmed])
        self.assertEqual(result["metadata"]["completed_actions"], 1)
        self.assertEqual(result["metadata"]["total_actions"], 3)
        self.assertEqual(len([body for path, body in self.qpet_calls if path == "deliveries"]), 1)

    async def test_qq_success_requires_primary_message_or_action_receipts(self) -> None:
        self.delivery_message_id = None
        message = {"session_id": "actual-host-stream-12001", "message_id": "internal-only",
                   "raw_message": [{"type": "text", "data": "fixture"}]}
        result = await self.plugin.send_qq(message, {"scope": PLUGIN.ROUTE_SCOPE})
        self.assertFalse(result["success"])
        self.assertNotIn("external_message_id", result)
        # A derived file view must not replace the canonical action evidence.
        self.delivery_progress = {"fileReceipts": [{"action": "upload_group_file", "status": "sent", "fileId": "orphan"}],
                                  "completedActions": 1, "totalActions": 1}
        result = await self.plugin.send_qq(message, {"scope": PLUGIN.ROUTE_SCOPE})
        self.assertFalse(result["success"])
        self.assertNotIn("external_message_id", result)

    async def test_host_file_uses_only_current_session_ticket_and_preserves_content(self) -> None:
        await self.post(self.event())
        self.host_chunked = True  # The real Host proxy removes Content-Length.
        self.delivery_message_id = None
        self.delivery_receipts = [{"action": "upload_group_file", "status": "sent", "fileId": "host-file-id", "name": "report.txt"}]
        result = await self.plugin.send_qq(self.host_file_message(), {"scope": PLUGIN.ROUTE_SCOPE})
        self.assertTrue(result["success"], result)
        self.assertEqual(self.host_requests, 1)
        body = [body for path, body in self.qpet_calls if path == "deliveries"][-1]
        self.assertEqual(body["segments"], [{"type": "file", "data": {
            "name": "report.txt", "file": "base64://" + base64.b64encode(self.host_bytes).decode()}}])
        self.assertNotIn("transfers", json.dumps(body))
        self.assertNotIn("file_ref", json.dumps(body))

    async def test_host_file_rejects_unknown_revoked_or_untrusted_transfer_sources(self) -> None:
        message = self.host_file_message()
        self.assertFalse((await self.plugin.send_qq(message, {"scope": PLUGIN.ROUTE_SCOPE}))["success"])
        self.assertEqual(self.host_requests, 0)
        await self.post(self.event())
        original = message["raw_message"][0]["data"]["url"]
        for changes in ({"url": original.replace(f":{self.config['ports']['maibotWeb']}/", ":1/")},
                        {"url": original.rsplit("/api/", 1)[0] + "/private"},
                        {"url": original + "?secret=1"}, {"url": original + "#fragment"},
                        {"url": original.replace("127.0.0.1", "localhost")}, {"file_ref": "../private"},
                        {"size": PLUGIN.MAX_MEDIA + 1}):
            result = await self.plugin.send_qq(self.host_file_message(**changes), {"scope": PLUGIN.ROUTE_SCOPE})
            self.assertFalse(result["success"], changes)
        self.config["cooperation"]["groups"] = []
        self.write_config()
        self.assertFalse((await self.plugin.send_qq(message, {"scope": PLUGIN.ROUTE_SCOPE}))["success"])
        self.assertEqual(self.host_requests, 0)
        self.assertFalse(any(path == "deliveries" for path, _ in self.qpet_calls))

    async def test_host_file_rejects_redirect_size_and_checksum_changes(self) -> None:
        await self.post(self.event())
        self.host_redirect = True
        self.assertFalse((await self.plugin.send_qq(self.host_file_message(), {"scope": PLUGIN.ROUTE_SCOPE}))["success"])
        self.assertEqual(self.unexpected_requests, 0)
        self.host_redirect = False
        self.host_chunked = True
        for changes in ({"size": len(self.host_bytes) - 1}, {"size": len(self.host_bytes) + 1}, {"sha256": "0" * 64}):
            self.assertFalse((await self.plugin.send_qq(self.host_file_message(**changes), {"scope": PLUGIN.ROUTE_SCOPE}))["success"])
        self.host_etag = '"' + "0" * 64 + '"'
        self.assertFalse((await self.plugin.send_qq(self.host_file_message(), {"scope": PLUGIN.ROUTE_SCOPE}))["success"])
        self.assertFalse(any(path == "deliveries" for path, _ in self.qpet_calls))

    async def test_host_context_overrides_model_identity_and_tool_executes_http(self) -> None:
        payload = trusted_payload({"query": "query", "stream_id": "attacker", "_qpet_context": {"stream_id": "attacker"}}, "actual-host-stream-12001")
        self.assertEqual(payload["_qpet_context"]["stream_id"], "actual-host-stream-12001")
        answer = await self.plugin.qpet_lookup(**payload)
        self.assertTrue(answer["success"])
        self.assertEqual(answer["content"], "AstrBot tool result")
        sent = [body for path, body in self.qpet_calls if path == "tools/astrbot"][-1]
        self.assertEqual(sent["streamId"], "actual-host-stream-12001")
        self.assertNotIn("scope", sent)

    async def test_tool_rejects_missing_host_context(self) -> None:
        answer = await self.plugin.qpet_lookup("query", stream_id="model-selected-scope")
        self.assertFalse(answer["success"])
        self.assertFalse(any(path == "tools/astrbot" for path, _ in self.qpet_calls))

    async def test_media_mentions_and_reply_are_structured(self) -> None:
        encoded = base64.b64encode(b"fixture image").decode()
        segments = [{"type": "at", "data": {"qq": "90001"}}, {"type": "reply", "data": {"id": "812"}},
                    {"type": "image", "data": {"file": "base64://" + encoded}}]
        _, result = await self.post(self.event(segments=segments))
        self.assertTrue(result["accepted"])
        message = [x["message"] for method, x in self.rpc_calls if method == "host.route_message"][0]
        self.assertEqual(message["raw_message"][0]["data"]["target_user_id"], "90001")
        self.assertEqual(message["raw_message"][1]["data"]["target_message_id"], "812")
        self.assertEqual(message["raw_message"][2]["binary_data_base64"], encoded)
        out = PLUGIN.outgoing_segments(message["raw_message"])
        self.assertEqual(out[2]["data"]["file"], "base64://" + encoded)

    async def test_media_rejects_local_file_reads_and_mass_mentions(self) -> None:
        for source in ("file:///C:/private.txt", "http://127.0.0.1:8317/private", "https://example.test/private"):
            with self.assertRaises(ValueError):
                await self.plugin._media({"file": source})
        with self.assertRaises(ValueError):
            PLUGIN.outgoing_segments([{"type": "at", "data": {"target_user_id": "all"}}])

    async def test_sdk_emoji_uses_llbot_image_subtype_contract(self) -> None:
        encoded = base64.b64encode(b"fixture animated emoji").decode()
        result = await self.plugin.send_qq({
            "session_id": "actual-host-stream-12001", "message_id": "mai-emoji-14",
            "raw_message": [{"type": "emoji", "data": "", "binary_data_base64": encoded}],
        }, {"scope": PLUGIN.ROUTE_SCOPE})
        self.assertTrue(result["success"])
        payload = [body for path, body in self.qpet_calls if path == "deliveries"][-1]
        # Pinned LLBot OB11MessageImage uses subType, unlike face.sub_type.
        # This also matches Q-PET's intentionally strict image field whitelist.
        self.assertEqual(payload["segments"], [{
            "type": "image", "data": {"file": "base64://" + encoded, "subType": 1},
        }])

    async def test_actual_maisaka_entry_ignores_managed_idle_timer(self) -> None:
        source = ROOT / "vendor/maibot/src/maisaka/reasoning_engine.py"
        tree = ast.parse(source.read_text(encoding="utf-8-sig"))
        cls = next(x for x in tree.body if isinstance(x, ast.ClassDef) and x.name == "MaisakaReasoningEngine")
        method = next(x for x in cls.body if isinstance(x, ast.AsyncFunctionDef) and x.name == "_prepare_turn_start_context")
        isolated = ast.Module(body=[method], type_ignores=[])
        ast.fix_missing_locations(isolated)
        values = {"TurnTrigger": object, "TurnStartContext": lambda *args: args}
        exec(compile(isolated, str(source), "exec"), values)
        runtime = SimpleNamespace(chat_stream=SimpleNamespace(scope="qpet-cooperation"),
            _message_turn_scheduler=SimpleNamespace(consume_silence_trigger=lambda: True, allows_timed_wakeup=True),
            _has_pending_messages=lambda: False, _is_reply_frequency_silent=lambda: False)
        # The fourth trigger is an optional desktop screen message. This idle
        # timer fixture has no screen event, so it must remain None, not False.
        engine = SimpleNamespace(_runtime=runtime, _drain_ready_turn_triggers=lambda _: (False, True, False, None))
        result = await values["_prepare_turn_start_context"](engine, "timeout")
        self.assertEqual(result, ([], None, False, False, False))

    async def test_actual_proactive_capability_rejects_another_plugin_for_managed_scope(self) -> None:
        source = ROOT / "vendor/maibot/src/plugin_runtime/capabilities/core.py"
        tree = ast.parse(source.read_text(encoding="utf-8-sig"))
        cls = next(x for x in tree.body if isinstance(x, ast.ClassDef) and x.name == "RuntimeCoreCapabilityMixin")
        method = next(x for x in cls.body if isinstance(x, ast.AsyncFunctionDef) and x.name == "_cap_maisaka_proactive_trigger")
        isolated = ast.Module(body=[method], type_ignores=[])
        ast.fix_missing_locations(isolated)
        values = {"Any": Any, "Dict": Dict, "logger": logging.getLogger("qpet-test")}
        exec(compile(isolated, str(source), "exec"), values)
        queued = []
        async def enqueue(**kwargs):
            queued.append(kwargs)
            return {"task_id": "real-host-task"}
        async def runtime(_):
            return SimpleNamespace(enqueue_proactive_task=enqueue)
        host_modules = {
            "src.chat.heart_flow.heartflow_manager": SimpleNamespace(HeartflowPolicyDeniedError=PermissionError,
                heartflow_manager=SimpleNamespace(get_or_create_heartflow_chat=runtime)),
            "src.chat.message_receive.chat_manager": SimpleNamespace(chat_manager=SimpleNamespace(
                get_existing_session_by_session_id=lambda _: SimpleNamespace(scope="qpet-cooperation")))
        }
        with patch.dict(sys.modules, host_modules):
            fn = values["_cap_maisaka_proactive_trigger"]
            args = {"stream_id": "real-host-stream", "intent": "say hello"}
            denied = await fn(None, "other.plugin", "maisaka.proactive.trigger", args)
            allowed = await fn(None, "qpet.cooperation-bridge", "maisaka.proactive.trigger", args)
        self.assertEqual(denied["error_code"], "qpet_scheduler_required")
        self.assertTrue(allowed["success"])
        self.assertEqual(len(queued), 1)


if __name__ == "__main__":
    unittest.main()
