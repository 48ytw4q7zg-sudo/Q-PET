"""Real installed AstrBot Context/Cron/WebChat and Q-PET plugin checks.

Run with the installed AstrBot Python after source installation. --source is
only for development against the vendored tree with actual upstream deps.
No QQ login, external model, public request or real credential is involved.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from aiohttp import web

ROOT = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser()
parser.add_argument("--source", action="store_true")
args, unittest_args = parser.parse_known_args()
SUITE = tempfile.TemporaryDirectory(prefix="qpet-astrbot-real-")
os.environ.update({"ASTRBOT_ROOT": SUITE.name, "OTEL_SDK_DISABLED": "true", "DO_NOT_TRACK": "1",
                   "ASTRBOT_DISABLE_METRICS": "1"})
if args.source:
    sys.path.insert(0, str(ROOT / "vendor/astrbot"))
sys.path.insert(0, str(ROOT / "integrations"))

from astrbot.core import db_helper, html_renderer
from astrbot.core.config.default import DEFAULT_CONFIG
from astrbot.core.cron.events import CronMessageEvent
from astrbot.core.cron.manager import CronJobManager
from astrbot.core.message.components import At, AtAll, File, Image, Node, Plain, Record, Reply
from astrbot.core.message.message_event_result import MessageChain, MessageEventResult, ResultContentType
from astrbot.core.platform.message_session import MessageSession
from astrbot.core.platform.message_type import MessageType
from astrbot.core.pipeline.process_stage.stage import ProcessStage
from astrbot.core.pipeline.respond.stage import RespondStage
from astrbot.core.pipeline.result_decorate.stage import ResultDecorateStage
from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import AiocqhttpMessageEvent
from astrbot.core.provider.entities import ProviderRequest
from astrbot.core.star.filter.platform_adapter_type import PlatformAdapterType, PlatformAdapterTypeFilter
from aiocqhttp import Event
from astrbot.core.platform.sources.webchat.webchat_adapter import WebChatAdapter
from astrbot.core.platform.sources.webchat.webchat_queue_mgr import webchat_queue_mgr
from astrbot.core.star.context import Context
from astrbot.core.star.star import star_map
from astrbot.core.star.star_handler import EventType, star_handlers_registry
from astrbot_plugin_qpet import main as plugin
from astrbot_plugin_qpet.delayed_delivery import normalize_chain
from astrbot_plugin_qpet.native_events import PROTOCOL as NATIVE, ROUTE as NATIVE_ROUTE, checked_envelope

TOKEN = "runtime-fixture-0123456789abcdef0123456789abcdef"
KEY = "runtime-key-id"
SESSION = "qpet-runtime-late"


class ActualAstrBotTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=SUITE.name)
        self.posts = []
        self.authorized = True
        self.receipt_event = asyncio.Event()
        self.native_pending = asyncio.Queue()
        self.native_replies = []
        app = web.Application()
        app.router.add_post("/bridge/v1/astrbot/deliveries", self.receive)
        app.router.add_get("/bridge/v1/astrbot/deliveries/{id}", self.receipt)
        app.router.add_get("/bridge/v1/pet/state", self.state)
        app.router.add_get(NATIVE_ROUTE, self.claim_native)
        app.router.add_post(NATIVE_ROUTE + "/reply", self.receive_native)
        self.runner = web.AppRunner(app, access_log=None)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.config = {"ports": {"qpetBridge": site._server.sockets[0].getsockname()[1]},
            "cooperation": {"enabled": True, "bridgeToken": TOKEN, "astrbotKeyId": KEY},
            "capabilities": {"urlReaderEnabled": True, "tts": {"mode": "native"}}}
        self.file = Path(self.tmp.name) / "suite.json"
        self.write_config()
        self.environment = patch.dict(os.environ, {"Q_PET_SUITE_CONFIG": str(self.file), "ASTRBOT_ROOT": self.tmp.name})
        self.environment.start()
        await db_helper.initialize()
        self.adapter = WebChatAdapter({"id": "webchat", "type": "webchat", "enable": True}, {}, asyncio.Queue())
        self.cron = CronJobManager(db_helper)
        self.context = Context(event_queue=asyncio.Queue(), config={}, db=db_helper,
            provider_manager=SimpleNamespace(llm_tools=SimpleNamespace(func_list=[])),
            platform_manager=SimpleNamespace(platform_insts=[self.adapter]),
            conversation_manager=None, message_history_manager=None, persona_manager=None,
            astrbot_config_mgr=SimpleNamespace(get_conf=lambda *_: {}), knowledge_base_manager=None,
            cron_manager=self.cron)
        self.plugin = plugin.QPetToolsPlugin(self.context)
        await self.plugin.initialize()
        self.session = MessageSession("webchat", MessageType.FRIEND_MESSAGE, "webchat!api_key:" + KEY + "!" + SESSION)

    def write_config(self):
        self.file.write_text(json.dumps(self.config), encoding="utf-8")

    async def asyncTearDown(self):
        await self.plugin.terminate()
        await self.cron.shutdown()
        await self.adapter.terminate()
        # Platform.send_by_session and AstrMessageEvent.send schedule native
        # Metric.upload coroutines. Disable telemetry and drain those tasks
        # before disposing SQLite or closing the per-test event loop.
        await asyncio.sleep(0)
        native_tasks = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()
                        and not task.done() and getattr(task.get_coro(), "__qualname__", "").startswith("Metric.")]
        if native_tasks:
            await asyncio.wait_for(asyncio.gather(*native_tasks), timeout=5)
        for key in list(webchat_queue_mgr.back_queues):
            webchat_queue_mgr.remove_back_queue(key)
        await self.runner.cleanup()
        await db_helper.engine.dispose()
        self.environment.stop()
        self.tmp.cleanup()

    async def claim_native(self, request):
        self.assertEqual(request.headers.get("Authorization"), "Bearer " + TOKEN)
        if self.native_pending.empty():
            return web.Response(status=204)
        return web.json_response(self.native_pending.get_nowait())

    async def receive_native(self, request):
        self.assertEqual(request.headers.get("Authorization"), "Bearer " + TOKEN)
        body = await request.json()
        self.assertEqual(set(body), {"protocol", "eventId", "text"})
        self.assertEqual(body["protocol"], NATIVE)
        self.native_replies.append(body)
        return web.json_response({"ok": True, "receipt": 12345})

    async def test_authorized_qq_event_uses_native_filter_and_pipeline_without_a_second_agent(self):
        self.config["qq"] = {"enabled": True}
        self.config["cooperation"]["astrbotNativeEvents"] = True
        self.write_config()
        raw = {"post_type": "message", "self_id": "90001", "time": 1234, "user_id": "22201", "group_id": "33301",
               "message_type": "group", "sub_type": "normal", "message_id": "45", "sender": {"user_id": "22201", "nickname": "Fixture"},
               "message": [{"type": "text", "data": {"text": "fixture"}}]}
        ident = "d" * 64
        await self.native_pending.put({"protocol": NATIVE, "eventId": ident, "oneBot": raw})
        event = await asyncio.wait_for(self.context.get_event_queue().get(), timeout=5)
        self.assertIsInstance(event, AiocqhttpMessageEvent)
        self.assertIsInstance(event.message_obj.raw_message, Event)
        self.assertEqual(event.message_obj.raw_message.group_id, 33301)
        self.assertTrue(PlatformAdapterTypeFilter(PlatformAdapterType.AIOCQHTTP).filter(event, {}))
        self.assertEqual(event.unified_msg_origin, "qpet-suite-qq:GroupMessage:33301")
        self.assertIs(event.get_extra("_api_key_allow_admin_role"), False)
        self.assertEqual(event.get_message_str(), "fixture")
        with self.assertRaises(ValueError):
            await event.bot.send_group_msg(group_id=44401, message="unauthorized")
        with self.assertRaises(ValueError):
            await event.bot.call_action("set_group_ban", group_id=33301, user_id=22201)
        with self.assertRaises(ValueError):
            await event.bot.send_group_msg(group_id=33301, message="[CQ:at,qq=all]")

        stage = ProcessStage()
        stage.ctx = SimpleNamespace(astrbot_config={"provider_settings": {"enable": True}})
        calls = []
        async def plugin_handler(native):
            self.assertIs(native, event)
            yield ProviderRequest(prompt="do not run this model")
            await native.send(MessageChain([Plain("authorized reply")]))
            yield None
        async def forbidden_agent(_):
            calls.append("unexpected agent")
            yield None
        stage.star_request_sub_stage = SimpleNamespace(process=plugin_handler)
        stage.agent_sub_stage = SimpleNamespace(process=forbidden_agent)
        event.is_at_or_wake_command = True
        event.set_extra("activated_handlers", [object()])
        async for _ in stage.process(event):
            pass
        self.assertEqual(calls, [])
        self.assertEqual(self.native_replies, [{"protocol": NATIVE, "eventId": ident, "text": "authorized reply"}])
        # Wake without any matching plugin/response must still not fall
        # through to the normal native Agent.
        event.set_extra("activated_handlers", [])
        event._has_send_oper = False
        async for _ in stage.process(event):
            pass
        self.assertEqual(calls, [])
        self.config["cooperation"]["astrbotNativeEvents"] = False
        self.write_config()
        with self.assertRaises(ValueError):
            await event.send(MessageChain([Plain("revoked")]))

    async def test_native_event_schema_fails_closed(self):
        for invalid in ({"post_type": "request"}, {"post_type": "notice", "notice_type": "group_admin"},
                        {"post_type": "message", "message_type": "private", "group_id": "33301"}):
            with self.assertRaises(ValueError):
                checked_envelope({"protocol": NATIVE, "eventId": "e" * 64,
                    "oneBot": {"self_id": "90001", "user_id": "22201", "time": 1, **invalid}})

    async def test_native_plain_reply_survives_actual_decoration_and_respond(self):
        self.config["qq"] = {"enabled": True}
        self.config["cooperation"]["astrbotNativeEvents"] = True
        self.write_config()
        cases = (
            ("default-forward", {}, "x" * 1601),
            ("mention", {"reply_with_mention": True}, "plain reply"),
            ("quote", {"reply_with_quote": True}, "plain reply"),
            ("segmented", {"segmented_reply": {"enable": True, "only_llm_result": False,
                                                "interval": "0,0"}}, "first。second。third。"),
            ("text-prefix", {"reply_prefix": "[fixture] "}, "plain reply"),
            ("maximum-text", {}, "x" * 2000),
        )
        for number, (name, settings, text) in enumerate(cases, 1):
            with self.subTest(name=name):
                config = copy.deepcopy(DEFAULT_CONFIG)
                for key, value in settings.items():
                    if isinstance(value, dict):
                        config["platform_settings"][key].update(value)
                    else:
                        config["platform_settings"][key] = value
                before = copy.deepcopy(config)
                provider = AsyncMock(return_value=None)
                ctx = SimpleNamespace(astrbot_config=config, plugin_manager=SimpleNamespace(
                    context=SimpleNamespace(get_using_tts_provider_async=provider)))
                raw = {"post_type": "message", "self_id": "90001", "time": 1234,
                       "user_id": "22201", "group_id": "33301", "message_type": "group",
                       "sub_type": "normal", "message_id": str(number),
                       "sender": {"user_id": "22201", "nickname": "Fixture"},
                       "message": [{"type": "text", "data": {"text": "request"}}]}
                ident = f"{number:064x}"
                await self.native_pending.put({"protocol": NATIVE, "eventId": ident, "oneBot": raw})
                event = await asyncio.wait_for(self.context.get_event_queue().get(), timeout=5)
                event.set_result(event.plain_result(text))
                decorate, respond = ResultDecorateStage(), RespondStage()
                await decorate.initialize(ctx)
                await respond.initialize(ctx)
                async for _ in decorate.process(event):
                    pass
                # Real upstream decoration, not hand-built Node/At/Reply fixtures.
                plain = all(isinstance(part, Plain) for part in event.get_result().chain)
                segmented = respond.is_seg_reply_required(event)
                count = len(self.native_replies)
                await respond.process(event)
                self.assertEqual(self.native_replies[count:], [{"protocol": NATIVE, "eventId": ident,
                    "text": settings.get("reply_prefix", "") + text}])
                self.assertTrue(plain)
                self.assertFalse(segmented)
                self.assertEqual(config, before)
                provider.assert_not_awaited()
                # The same saved preferences still decorate ordinary AstrBot events.
                event.qpet_native_plugins_only = False
                event.set_result(event.plain_result(text))
                async for _ in decorate.process(event):
                    pass
                if name in {"default-forward", "maximum-text"}:
                    self.assertEqual([type(part).__name__ for part in event.get_result().chain], ["Node"])
                elif name in {"mention", "quote"}:
                    self.assertEqual(type(event.get_result().chain[0]).__name__, "At" if name == "mention" else "Reply")
                elif name == "segmented":
                    self.assertTrue(respond.is_seg_reply_required(event))
                self.assertEqual(config, before)
        event.qpet_native_plugins_only = True
        for rejected in ("x" * 2001, "[CQ:at,qq=all]"):
            with self.assertRaises(ValueError):
                await event.send(MessageChain([Plain(rejected)]))
        self.assertEqual(len(self.native_replies), len(cases))

    async def test_native_decoration_preserves_result_hooks_and_content_safety(self):
        self.config["qq"] = {"enabled": True}
        self.config["cooperation"]["astrbotNativeEvents"] = True
        self.write_config()
        raw = {"post_type": "message", "self_id": "90001", "time": 1234,
               "user_id": "22201", "group_id": "33301", "message_type": "group", "sub_type": "normal",
               "message_id": "99", "sender": {"user_id": "22201", "nickname": "Fixture"},
               "message": [{"type": "text", "data": {"text": "request"}}]}
        await self.native_pending.put({"protocol": NATIVE, "eventId": "f" * 64, "oneBot": raw})
        event = await asyncio.wait_for(self.context.get_event_queue().get(), timeout=5)
        config = copy.deepcopy(DEFAULT_CONFIG)
        config["content_safety"]["also_use_in_response"] = True
        config["content_safety"]["internal_keywords"]["extra_keywords"] = ["fixture-denied"]
        config["platform_settings"].update(reply_prefix="[prefix] ", reply_with_quote=True)
        before = copy.deepcopy(config)
        ctx = SimpleNamespace(astrbot_config=config, plugin_manager=SimpleNamespace(
            context=SimpleNamespace(get_using_tts_provider_async=AsyncMock(return_value=None))))
        decorate, respond = ResultDecorateStage(), RespondStage()
        await decorate.initialize(ctx)
        await respond.initialize(ctx)
        seen = []
        async def hook(native):
            seen.append(native)
            native.get_result().chain[0].text += " [hook]"
        handler = SimpleNamespace(handler_module_path="fixture.decorator", handler_name="decorate", handler=hook)
        event.set_result(event.plain_result("safe reply").set_result_content_type(ResultContentType.LLM_RESULT))
        with patch.dict(star_map, {"fixture.decorator": SimpleNamespace(name="Fixture")}), patch.object(
                star_handlers_registry, "get_handlers_by_event_type",
                side_effect=lambda kind, **_: [handler] if kind == EventType.OnDecoratingResultEvent else []):
            async for _ in decorate.process(event):
                pass
            await respond.process(event)
        self.assertEqual(seen, [event])
        self.assertEqual(self.native_replies, [{"protocol": NATIVE, "eventId": "f" * 64,
                                             "text": "[prefix] safe reply [hook]"}])
        event.set_result(event.plain_result("fixture-denied").set_result_content_type(ResultContentType.LLM_RESULT))
        event.is_at_or_wake_command = True
        async for _ in decorate.process(event):
            pass
        self.assertTrue(event.is_stopped())
        self.assertNotIn("fixture-denied", event.get_result().get_plain_text())
        self.assertEqual(len(self.native_replies), 1)
        self.assertEqual(config, before)

    async def native_pipeline_event(self, identity):
        self.config["qq"] = {"enabled": True}
        self.config["cooperation"]["astrbotNativeEvents"] = True
        self.write_config()
        raw = {"post_type": "message", "self_id": "90001", "time": 1234, "user_id": "22201", "group_id": "33301",
               "message_type": "group", "sub_type": "normal", "message_id": str(identity),
               "sender": {"user_id": "22201", "nickname": "Fixture"},
               "message": [{"type": "text", "data": {"text": "fixture"}}]}
        await self.native_pending.put({"protocol": NATIVE, "eventId": f"{identity:064x}", "oneBot": raw})
        return await asyncio.wait_for(self.context.get_event_queue().get(), timeout=5)

    async def native_response_stages(self, event, config):
        context = SimpleNamespace(astrbot_config=config, plugin_manager=SimpleNamespace(context=self.context))
        decorate, respond = ResultDecorateStage(), RespondStage()
        await decorate.initialize(context)
        await respond.initialize(context)
        async for _ in decorate.process(event):
            pass
        if not event.is_stopped():
            await respond.process(event)

    async def test_native_multiple_plain_components_and_t2i_preference_remain_text(self):
        for identity, t2i_enabled in enumerate((False, True), 101):
            with self.subTest(t2i=t2i_enabled):
                event = await self.native_pipeline_event(identity)
                config = copy.deepcopy(DEFAULT_CONFIG)
                config["t2i"] = t2i_enabled
                config["platform_settings"]["reply_prefix"] = "saved prefix: "
                text = "x" * 1600
                event.set_result(MessageEventResult(chain=[Plain(text[:800]), Plain(text[800:])]))
                saved = copy.deepcopy(config)
                preference_file = Path(self.tmp.name) / "native-pipeline-preferences.json"
                preference_file.write_text(json.dumps(config), encoding="utf-8")
                before = preference_file.read_bytes()
                count = len(self.native_replies)
                with patch.object(self.context, "get_using_tts_provider_async", AsyncMock(return_value=None)) as tts, \
                     patch.object(html_renderer, "render_t2i", AsyncMock(return_value="https://example.invalid/fixture.png")) as render:
                    await self.native_response_stages(event, config)
                self.assertEqual(self.native_replies[count:], [{"protocol": NATIVE, "eventId": f"{identity:064x}",
                    "text": "saved prefix: " + text}])
                self.assertEqual(config, saved)
                self.assertEqual(preference_file.read_bytes(), before)
                tts.assert_not_called()
                render.assert_not_called()

    async def test_native_decoration_hook_cannot_add_media_to_authorized_reply(self):
        event = await self.native_pipeline_event(302)
        config = copy.deepcopy(DEFAULT_CONFIG)
        calls = []
        async def hook(current):
            calls.append(current.unified_msg_origin)
            current.get_result().chain.append(Image.fromURL("https://example.invalid/fixture.png"))
        label = "qpet_native_pipeline_fixture"
        handler = SimpleNamespace(handler_module_path=label, handler_name="decorate", handler=hook)
        event.set_result(event.plain_result("plain before plugin hook"))
        with patch.object(star_handlers_registry, "get_handlers_by_event_type",
                          side_effect=lambda kind, **_: [handler] if kind == EventType.OnDecoratingResultEvent else []), \
             patch.dict(star_map, {label: SimpleNamespace(name="Native fixture")}), \
             patch.object(self.context, "get_using_tts_provider_async", AsyncMock(return_value=None)):
            await self.native_response_stages(event, config)
        self.assertEqual(calls, ["qpet-suite-qq:GroupMessage:33301"])
        self.assertEqual(self.native_replies, [], "the hook runs, but media cannot reach QQ")

    async def test_other_native_astrbot_events_keep_saved_reply_decorations(self):
        scoped = await self.native_pipeline_event(401)
        event = AiocqhttpMessageEvent(scoped.message_str, scoped.message_obj, scoped.platform_meta, scoped.session_id, scoped.bot)
        config = copy.deepcopy(DEFAULT_CONFIG)
        config["platform_settings"].update(reply_with_mention=True, reply_with_quote=True)
        context = SimpleNamespace(astrbot_config=config, plugin_manager=SimpleNamespace(context=self.context))
        stage = ResultDecorateStage()
        await stage.initialize(context)
        with patch.object(self.context, "get_using_tts_provider_async", AsyncMock(return_value=None)):
            event.set_result(event.plain_result("native unbridged text"))
            async for _ in stage.process(event):
                pass
            self.assertEqual([type(item) for item in event.get_result().chain], [Reply, At, Plain])
            event.set_result(event.plain_result("x" * 1600))
            async for _ in stage.process(event):
                pass
            self.assertEqual([type(item) for item in event.get_result().chain], [Node])

    async def native_streaming_response(self, fragments, event_id):
        self.config["qq"] = {"enabled": True}
        self.config["cooperation"]["astrbotNativeEvents"] = True
        self.write_config()
        raw = {"post_type": "message", "self_id": "90001", "time": 1234,
               "user_id": "22201", "group_id": "33301", "message_type": "group", "sub_type": "normal",
               "message_id": "101", "sender": {"user_id": "22201", "nickname": "Fixture"},
               "message": [{"type": "text", "data": {"text": "streaming fixture"}}]}
        await self.native_pending.put({"protocol": NATIVE, "eventId": event_id, "oneBot": raw})
        event = await asyncio.wait_for(self.context.get_event_queue().get(), timeout=5)
        config = copy.deepcopy(DEFAULT_CONFIG)
        config["provider_settings"]["unsupported_streaming_strategy"] = "realtime_segmenting"
        before = copy.deepcopy(config)
        ctx = SimpleNamespace(astrbot_config=config, plugin_manager=SimpleNamespace(context=self.context))
        decorate, respond = ResultDecorateStage(), RespondStage()
        await decorate.initialize(ctx)
        await respond.initialize(ctx)
        async def stream():
            for components in fragments:
                yield MessageChain(components)
        event.set_result(MessageEventResult(result_content_type=ResultContentType.STREAMING_RESULT, async_stream=stream()))
        try:
            async for _ in decorate.process(event):
                pass
            await asyncio.wait_for(respond.process(event), timeout=10)
        finally:
            self.assertEqual(config, before, "Native delivery must not rewrite the saved streaming preference")

    async def test_native_streaming_plain_reply_is_one_complete_delivery(self):
        await self.native_streaming_response(
            [[Plain("first sentence。")], [Plain("second sentence。")]], "a" * 64)
        self.assertEqual(self.native_replies, [{"protocol": NATIVE, "eventId": "a" * 64,
            "text": "first sentence。second sentence。"}])

    async def test_native_streaming_over_limit_is_rejected_before_delivery(self):
        with self.assertRaises(ValueError):
            await self.native_streaming_response(
                [[Plain("x" * 1000 + "。")], [Plain("y" * 1000 + "。")]], "b" * 64)
        self.assertEqual(self.native_replies, [], "A later length failure must not leave an already sent first fragment")

    async def test_native_streaming_non_plain_is_rejected_before_delivery(self):
        with self.assertRaises(ValueError):
            await self.native_streaming_response(
                [[Plain("first sentence。")], [Image.fromURL("https://example.invalid/fixture.png")]], "c" * 64)
        self.assertEqual(self.native_replies, [], "Reject the complete media-containing reply before sending any text")

    async def test_native_streaming_cq_is_rejected_before_delivery(self):
        with self.assertRaises(ValueError):
            await self.native_streaming_response(
                [[Plain("first sentence。")], [Plain("[CQ:at,qq=all]。")]], "d" * 64)
        self.assertEqual(self.native_replies, [], "Reject the complete CQ-containing reply before sending any text")

    async def receive(self, request):
        self.assertEqual(request.headers.get("Authorization"), "Bearer " + TOKEN)
        body = await request.json()
        self.assertEqual(body["protocol"], "qpet-cooperation-v1")
        self.assertEqual(body["sessionId"], SESSION)
        self.assertEqual(set(body), {"protocol", "sessionId", "deliveryId", "segments"})
        self.posts.append(body)
        self.receipt_event.set()
        return web.json_response({"ok": True, "status": "sent", "receipt": {"messageId": "fixture-receipt"}})

    async def receipt(self, request):
        self.assertEqual(request.query.get("sessionId"), SESSION)
        found = any(body["deliveryId"] == request.match_info["id"] for body in self.posts)
        return web.json_response({"ok": True, "status": "sent" if found else "not_found"})

    async def state(self, request):
        self.assertEqual(request.headers.get("Authorization"), "Bearer " + TOKEN)
        if not self.authorized or request.query.get("sessionId") != SESSION:
            return web.json_response({"error": "not authorized"}, status=403)
        return web.json_response({"name": "Q-PET", "scope": "desktop"})

    async def test_real_cron_after_sse_close_returns_once_to_qpet(self):
        queue = webchat_queue_mgr.get_or_create_back_queue("active-sse", SESSION)
        await self.context.send_message(self.session, MessageChain([Plain("during SSE")]))
        first = await asyncio.wait_for(queue.get(), timeout=2)
        self.assertEqual(first["type"], "plain")
        self.assertEqual(first["data"], "during SSE")
        self.assertEqual(self.posts, [], "An active SSE request must not also use the callback")
        self.assertFalse(self.plugin._outbox.entries)
        webchat_queue_mgr.remove_back_queue("active-sse")
        event = CronMessageEvent(context=self.context, session=self.session, message="fixture timer")
        async def scheduled_handler():
            await event.send(MessageChain([Plain("delayed scheduled result")]))
        job = await self.cron.add_basic_job(name="Q-PET delayed fixture", cron_expression="0 0 * * *", handler=scheduled_handler, enabled=False)
        try:
            await self.cron.run_job_now(job.job_id)
            await asyncio.wait_for(self.receipt_event.wait(), timeout=5)
            stored = await db_helper.get_cron_job(job.job_id)
            self.assertEqual(stored.status, "completed")
            self.assertEqual(len(self.posts), 1)
            self.assertEqual(self.posts[0]["segments"], [{"type": "text", "data": {"text": "delayed scheduled result"}}])
            self.assertEqual(webchat_queue_mgr.list_back_request_ids(SESSION), [])
        finally:
            await self.cron.delete_job(job.job_id)

    async def test_other_astr_users_and_non_qpet_sessions_are_not_forwarded(self):
        other = MessageSession("webchat", MessageType.FRIEND_MESSAGE, "webchat!api_key:other-owner!" + SESSION)
        native = MessageSession("webchat", MessageType.FRIEND_MESSAGE, "webchat!api_key:" + KEY + "!native-session")
        for session in (other, native):
            await self.context.send_message(session, MessageChain([Plain("native only")]))
        self.assertFalse(self.plugin._outbox.entries)
        self.assertEqual(self.posts, [])

    async def test_passive_websocket_subscriber_does_not_consume_late_callback(self):
        queue = webchat_queue_mgr.get_or_create_back_queue("ws_sub_fixture", SESSION)
        await self.context.send_message(self.session, MessageChain([Plain("passive subscriber")]))
        await asyncio.wait_for(self.receipt_event.wait(), timeout=5)
        self.assertEqual((await queue.get())["data"], "passive subscriber")
        self.assertEqual(len(self.posts), 1)

    async def tool_context(self, owner=KEY, session=SESSION):
        message = await self.adapter.convert_message(("api_key:" + owner, session,
            {"message_id": "fixture-input", "message": [{"type": "plain", "text": "read a public URL"}]}))
        return SimpleNamespace(context=SimpleNamespace(event=self.adapter.create_event(message)))

    async def test_real_function_tool_requires_host_owner_scope_and_enabled_reader(self):
        tool = next(tool for tool in self.context.provider_manager.llm_tools.func_list if tool.name == "qpet_read_url")
        self.assertEqual(set(tool.parameters["properties"]), {"url"})
        with patch.object(plugin, "read_public_document", AsyncMock(return_value={"ok": True, "content": "fixture", "sources": [{"url": "https://example.com/"}]})) as reader:
            good = json.loads(await tool.call(await self.tool_context(), url="https://example.com/"))
            self.assertTrue(good["ok"])
            self.assertEqual(reader.await_count, 1)
            for owner, session in (("other-owner", SESSION), (KEY, "qpet-unknown")):
                result = json.loads(await tool.call(await self.tool_context(owner, session), url="https://example.com/"))
                self.assertFalse(result["ok"])
            self.config["capabilities"]["urlReaderEnabled"] = False
            self.write_config()
            self.assertFalse(json.loads(await tool.call(await self.tool_context(), url="https://example.com/"))["ok"])
            self.assertEqual(reader.await_count, 1)

    async def test_real_media_components_are_bounded_and_confined(self):
        data = Path(os.environ["ASTRBOT_ROOT"]) / "data"
        attachments = data / "attachments"
        attachments.mkdir(exist_ok=True)
        media = attachments / "fixture.png"
        png = b"\x89PNG\r\n\x1a\nfixture"
        media.write_bytes(png)
        result = await normalize_chain(MessageChain([Plain("picture"), Image.fromFileSystem(str(media))]), (attachments,))
        self.assertEqual(base64.b64decode(result[1]["data"]["file"][9:]), png)
        file_result = await normalize_chain(MessageChain([File(name="fixture.png", file=str(media))]), (attachments,))
        self.assertEqual(file_result[0]["type"], "file")
        self.assertEqual(file_result[0]["data"]["name"], "fixture.png")
        private = data / "config-private.txt"
        private.write_text("private fixture", encoding="utf-8")
        for chain in (MessageChain([Image.fromFileSystem(str(private))]), MessageChain([File(name="private.txt", file=str(private))]), MessageChain([AtAll()]), MessageChain([Reply(id="native-webchat-id")])):
            with self.assertRaises(ValueError):
                await normalize_chain(chain, (attachments,))
        self.config["capabilities"]["tts"]["mode"] = "disabled"
        self.write_config()
        wave = base64.b64encode(b"RIFF\x00\x00\x00\x00WAVEfixture").decode()
        with self.assertRaises(ValueError):
            await self.plugin._late_delivery(self.session.session_id, MessageChain([Record.fromBase64(wave)]), "astr-late-" + "3" * 32)
        self.assertEqual(self.plugin._outbox.entries["astr-late-" + "3" * 32]["status"], "failed")
        self.assertEqual(self.posts, [])


if __name__ == "__main__":
    try:
        unittest.main(argv=[sys.argv[0], *unittest_args], exit=False, verbosity=2).result.wasSuccessful() or sys.exit(1)
    finally:
        SUITE.cleanup()
