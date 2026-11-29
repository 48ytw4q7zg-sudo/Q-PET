"""Restricted Q-PET tools registered with AstrBot's real FunctionTool API."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import asyncio
import json
import os

from astrbot.api.star import Context, Star, register
from astrbot.core.agent.run_context import ContextWrapper
from astrbot.core.agent.tool import FunctionTool, ToolExecResult
from astrbot.core.astr_agent_context import AstrAgentContext

import aiohttp

PET_ACTIONS = ["doze", "stretch", "coffee", "inspect", "snack", "blush", "cube", "surprise"]


def _connection() -> tuple[str, str, str]:
    path = os.environ.get("Q_PET_SUITE_CONFIG")
    if not path:
        root = os.environ.get("Q_PET_SUITE_ROOT")
        if not root:
            raise ValueError("Launch AstrBot from the managed Q-PET suite.")
        path = str(Path(root) / "config" / "suite.json")
    file = Path(path)
    if file.stat().st_size > 1024 * 1024:
        raise ValueError("Q-PET configuration is too large.")
    config = json.loads(file.read_text(encoding="utf-8-sig"))
    coop = config["cooperation"]
    token, key_id = str(coop.get("bridgeToken", "")), str(coop.get("astrbotKeyId", ""))
    port = int(config["ports"].get("qpetBridge", 17670))
    if not coop.get("enabled") or len(token) < 32 or not key_id or not 1 <= port <= 65535:
        raise ValueError("Q-PET cooperation is not configured.")
    return f"http://127.0.0.1:{port}", token, key_id


class _QPetTool(FunctionTool[AstrAgentContext]):
    def __init__(self, name: str, description: str, path: str, *, action: bool = False) -> None:
        super().__init__(name=name, description=description,
                         parameters={"type": "object", "properties": {
                             "action": {"type": "string", "enum": PET_ACTIONS}
                         } if action else {}, "required": ["action"] if action else [], "additionalProperties": False})
        self.path = path
        self.is_action = action

    async def call(self, context: ContextWrapper[AstrAgentContext], **kwargs: Any) -> ToolExecResult:
        try:
            home, token, key_id = await asyncio.to_thread(_connection)
            # WebChat appends both API-key owner and logical session to the
            # event's session_id. These values come from Host context, never
            # from a model-selected tool parameter or message text.
            actual = context.context.event.get_session_id()
            prefix = "webchat!api_key:" + key_id + "!"
            if not actual.startswith(prefix):
                return json.dumps({"ok": False, "error": "This tool is restricted to Q-PET Agent sessions."})
            session_id = actual[len(prefix):]
            if not session_id.startswith("qpet-") or len(session_id) > 128:
                raise ValueError("Invalid Q-PET Agent session.")
            body: dict[str, Any] = {"protocol": "qpet-cooperation-v1", "sessionId": session_id}
            if self.is_action:
                action = kwargs.get("action")
                if action not in PET_ACTIONS:
                    raise ValueError("Unsupported Q-PET action.")
                body["action"] = action
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10), trust_env=False) as session:
                method = session.post if self.is_action else session.get
                extra = {"json": body} if self.is_action else {"params": {"sessionId": session_id}}
                async with method(home + self.path, headers={"Authorization": "Bearer " + token},
                                  allow_redirects=False, **extra) as response:
                    if not 200 <= response.status < 300:
                        return json.dumps({"ok": False, "error": f"Q-PET tool HTTP {response.status}"})
                    data = bytearray()
                    async for chunk in response.content.iter_chunked(16384):
                        data.extend(chunk)
                        if len(data) > 65536:
                            raise ValueError("Q-PET tool response is too large.")
                    return json.dumps(json.loads(data), ensure_ascii=False)
        except (OSError, ValueError, KeyError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
            return json.dumps({"ok": False, "error": "Q-PET tool unavailable: " + type(exc).__name__})


@register("qpet_tools", "Q-PET contributors", "Q-PET scoped state and desktop action tools", "1.1.0")
class QPetToolsPlugin(Star):
    def __init__(self, context: Context) -> None:
        super().__init__(context)
        self.context.add_llm_tools(
            _QPetTool("qpet_get_state", "读取当前 Q-PET 角色状态和本次会话允许的摘要，不读取其他群或私聊。", "/bridge/v1/pet/state"),
            _QPetTool("qpet_suggest_action", "请求 Q-PET 播放允许的桌宠动作。", "/bridge/v1/pet/actions", action=True),
        )
