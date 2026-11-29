"""Exercise the installed MaiBot Host registration, schemas and Runner envelope.

Run in an initialized private MaiBot instance with the managed bridge deployed.
This does not start an IPC server or claim a complete runtime smoke test.
"""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import asyncio
import json
import os

from src.core.tooling import ToolAvailabilityContext, ToolInvocation
from src.llm_models.payload_content.context_item import ContextItemMeta, ContextToolCall, FunctionCallItem
from src.maisaka.chat_loop_service import MaisakaChatLoopService, chat_manager
from src.maisaka.tool_arguments import filter_tool_call_items
from src.plugin_runtime.component_query import ComponentQueryService
from src.plugin_runtime.host.component_registry import ComponentRegistry
from src.plugin_runtime.protocol.envelope import Envelope, MessageType
from src.plugin_runtime.runner.runner_main import PluginRunner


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
    return {"actualHostPluginLoader": True, "actualComponentRegistration": True,
            "deferredPlatformSchema": True, "queryPreserved": True,
            "actualRunnerEnvelope": True, "untrustedContextRejected": True,
            "hostRuntimeStarted": False, "qqStarted": False}


if __name__ == "__main__":
    print(json.dumps(asyncio.run(check()), ensure_ascii=False))
