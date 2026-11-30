"""Exercise the installed MaiBot Host registration, schemas and Runner envelope.

Run in an initialized private MaiBot instance with the managed bridge deployed.
This does not start an IPC server or claim a complete runtime smoke test.
"""
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch

import asyncio
import io
import json
import os
import threading
import wave

from src.core.tooling import ToolAvailabilityContext, ToolInvocation
from src.config.model_configs import APIProvider
from src.llm_models.model_client.openai_client import OpenaiClient
from src.llm_models.payload_content.context_item import ContextItemMeta, ContextToolCall, FunctionCallItem
from src.maisaka.chat_loop_service import MaisakaChatLoopService, chat_manager
from src.maisaka.tool_arguments import filter_tool_call_items
from src.plugin_runtime.component_query import ComponentQueryService
from src.plugin_runtime.host.component_registry import ComponentRegistry
from src.plugin_runtime.protocol.envelope import Envelope, MessageType
from src.plugin_runtime.runner.runner_main import PluginRunner


async def check_tts_client() -> None:
    """Exercise the actual installed OpenAI client and SDK over loopback HTTP."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(bytes(80))
    audio = buffer.getvalue()
    calls = []
    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, self.headers.get("Authorization"), body))
            model = body.get("model", "deepseek-tts")
            data = b'{"error":"not audio"}' if model == "invalid-audio" else audio
            if model == "truncated-audio":
                data = audio[:50]
            mime = "application/json" if model == "invalid-audio" else "audio/wav"
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    provider = APIProvider(name="qpet-tts-http-fixture", base_url=f"http://127.0.0.1:{server.server_port}/v1",
                           api_key="tts-fixture-key", client_type="openai", timeout=10)
    client = OpenaiClient(provider)
    try:
        result = await client.synthesize_speech("vendor/tts-standard", "真实 SDK 音频测试", "coral")
        assert result.data == audio and result.media_type == "audio/wav"
        assert calls[-1] == ("/v1/audio/speech", "Bearer tts-fixture-key", {
            "model": "vendor/tts-standard", "input": "真实 SDK 音频测试", "voice": "coral", "response_format": "wav"})
        await client.synthesize_speech("step-tts-mini", "原有 Step 协议", None)
        assert calls[-1][2]["voice"] == "cixingnansheng"
        await client.synthesize_speech("deepseek-tts", "原有 DeepSeek 协议", None)
        assert calls[-1][0] == "/v1/tools/tts" and calls[-1][2]["voice_id"] == "stella"
        for model in ("invalid-audio", "truncated-audio"):
            try:
                await client.synthesize_speech(model, "错误媒体不能作为音频发送", "alloy")
            except ValueError:
                pass
            else:
                raise AssertionError("An invalid or truncated response was accepted as WAV")
    finally:
        await client.client.close()
        await asyncio.to_thread(server.shutdown)
        server.server_close()
        thread.join(timeout=2)


async def check() -> dict[str, object]:
    instance = Path(os.environ["MAIBOT_INSTANCE_DIR"])
    runner = PluginRunner("unused-host-contract-fixture", "fixture-token", [str(instance / "plugins")])
    loaded = runner._loader.discover_and_load([str(instance / "plugins")])
    assert not runner._loader._failed_plugins, runner._loader._failed_plugins
    meta = next(p for p in loaded if p.plugin_id == "qpet.cooperation-bridge")
    runner._loader.set_loaded_plugin(meta)
    registration = await runner._build_plugin_registration_payload(meta)
    registry = ComponentRegistry()
    registry.register_plugin_components(meta.plugin_id, [c.model_dump() for c in registration.components])
    names = {c.name for c in registration.components}
    assert {"qpet_lookup", "qpet_cooperation_gateway", "qpet_desktop_gateway"}.issubset(names)

    def available(context: ToolAvailabilityContext):
        return registry.get_components_by_type(
            "TOOL", session_id=context.session_id, is_group_chat=context.is_group_chat,
            group_id=context.group_id, platform=context.platform,
        )

    session = SimpleNamespace(session_id="actual-host-contract-session", is_group_session=False,
                              platform="qpet_desktop", group_id="", user_id="desktop")
    service = MaisakaChatLoopService.__new__(MaisakaChatLoopService)
    service._session_id = session.session_id
    service._is_group_chat = False
    # An omitted platform is fail-closed, so it cannot restore a deferred
    # platform-restricted schema. This was the actual Windows runtime failure.
    assert not available(ToolAvailabilityContext(session_id=session.session_id, is_group_chat=False))
    with patch.object(chat_manager, "get_session_by_session_id", return_value=session):
        context = service._build_tool_availability_context()
    assert context.platform == session.platform and context.user_id == session.user_id
    entry = next(c for c in available(context) if c.name == "qpet_lookup")
    schema = ComponentQueryService._build_tool_parameters_schema(entry)
    assert schema["required"] == ["query"] and set(schema["properties"]) == {"query"}
    assert not available(ToolAvailabilityContext(session_id=session.session_id, platform="unrelated"))
    call = FunctionCallItem(
        meta=ContextItemMeta.create(logical_turn_id="host-contract-turn"),
        tool_call=ContextToolCall.create(call_id="host-contract-call", func_name="qpet_lookup",
                                        args={"query": "contract check", "_qpet_context": {"stream_id": "untrusted"}}),
    )
    filtered = filter_tool_call_items((call,), {"qpet_lookup": schema})[0].tool_call.materialize_args()
    assert filtered == {"query": "contract check"}
    payload = ComponentQueryService._build_tool_invocation_payload(
        ToolInvocation("qpet_lookup", arguments=filtered, call_id="host-contract-call"), None,
    )
    # Use the real decorated Runner method and Pydantic envelope, not a direct
    # plugin method call. With no session authority the correctly unpacked call
    # must return the plugin's explicit context rejection, never TypeError.
    response = await runner._handle_invoke(Envelope(
        request_id=1, message_type=MessageType.REQUEST, method="plugin.invoke_tool",
        plugin_id=meta.plugin_id, payload={"component_name": "qpet_lookup", "args": payload},
    ))
    assert not response.error, response.error
    assert response.payload.get("success") is True, response.payload
    result = response.payload["result"]
    assert result["success"] is False and "可信会话" in result["error"], result
    await check_tts_client()
    return {"actualHostPluginLoader": True, "actualComponentRegistration": True,
            "deferredPlatformSchema": True, "queryPreserved": True,
            "actualRunnerEnvelope": True, "untrustedContextRejected": True,
            "actualTtsHttpClient": True, "ttsMediaValidation": True,
            "hostRuntimeStarted": False, "qqStarted": False}


if __name__ == "__main__":
    print(json.dumps(asyncio.run(check()), ensure_ascii=False))
