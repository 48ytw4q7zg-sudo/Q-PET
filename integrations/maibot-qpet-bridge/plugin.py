"""MaiBot MessageGateway bridge for the Q-PET cooperative runtime."""
from __future__ import annotations

import asyncio
import os
from typing import Any, Dict

import aiohttp
from maibot_sdk import API, ConfigWidget, ConfigWidgetState, MaiBotPlugin, MessageGateway, Tool

GATEWAY = "qpet_cooperation_gateway"
PLATFORM = "qq"


class Settings(dict):
    """Plain settings so the plugin can load without importing Pydantic models."""


class QPetBridgePlugin(MaiBotPlugin):
    config_model = None
    config_widgets = [ConfigWidget(id="status", kind="status", label="Q-PET 协作桥")]

    def __init__(self) -> None:
        super().__init__()
        self.session: aiohttp.ClientSession | None = None
        self.worker: asyncio.Task[None] | None = None
        self.ready = False
        self.status = "等待 Q-PET 连接"

    @property
    def home(self) -> str:
        return os.getenv("Q_PET_BRIDGE_URL", "http://127.0.0.1:17670")

    @property
    def token(self) -> str:
        return os.getenv("Q_PET_BRIDGE_TOKEN", "")

    async def on_load(self) -> None:
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10))
        self.worker = asyncio.create_task(self._connect(), name="qpet-bridge-connect")

    async def on_unload(self) -> None:
        if self.worker:
            self.worker.cancel()
            try:
                await self.worker
            except asyncio.CancelledError:
                pass
        if self.session:
            await self.session.close()
            self.session = None
        await self._set_ready(False)

    async def get_config_widget_state(self) -> Dict[str, ConfigWidgetState]:
        tone = "success" if self.ready else "neutral"
        return {"status": ConfigWidgetState(text=self.status, tone=tone)}

    async def _call(self, path: str, body: Dict[str, Any]) -> Dict[str, Any]:
        assert self.session is not None
        async with self.session.post(self.home + path, json=body,
                                     headers={"Authorization": "Bearer " + self.token}) as response:
            response.raise_for_status()
            return await response.json()

    async def _set_ready(self, ready: bool) -> None:
        await self.ctx.gateway.update_state(
            gateway_name=GATEWAY, ready=ready, platform=PLATFORM,
            account_id=os.getenv("Q_PET_BOT_QQ", ""),
            metadata={"bridge": "qpet-cooperation-v1"},
        )
        self.ready = ready

    async def _connect(self) -> None:
        while True:
            try:
                await self._call("/bridge/v1/handshake", {"protocol": "qpet-cooperation-v1"})
                await self._set_ready(True)
                self.status = "Q-PET 协作桥已连接"
                return
            except Exception as exc:  # connection state is retried, never fatal to MaiBot
                self.status = "等待 Q-PET：" + type(exc).__name__
                await asyncio.sleep(3)

    async def receive(self, event: Dict[str, Any]) -> Dict[str, Any]:
        """Route one Q-PET event into MaiBot's normalized chat pipeline."""
        scope = event.get("scope") or {}
        message = {
            "platform": PLATFORM,
            "account_id": str(scope.get("botQQ") or os.getenv("Q_PET_BOT_QQ", "")),
            "message_id": str(event.get("messageId") or event.get("taskId")),
            "timestamp": str(event.get("timestamp") or ""),
            "message_info": {
                "user_info": {"user_id": str((event.get("sender") or {}).get("qq") or ""),
                              "user_nickname": str((event.get("sender") or {}).get("nickname") or "")},
                "additional_config": {"qpet_scope": scope},
            },
            "raw_message": event.get("segments") or [{"type": "text", "data": str(event.get("text") or "")}],
            "is_picture": any(segment.get("type") == "image" for segment in event.get("segments") or []),
        }
        if scope.get("kind") == "group":
            message["message_info"]["group_info"] = {"group_id": str(scope.get("id"))}
        accepted = await self.ctx.gateway.route_message(
            gateway_name=GATEWAY, message=message,
            external_message_id=str(event.get("messageId") or event.get("taskId")),
            dedupe_key=str(event.get("taskId") or event.get("messageId")),
        )
        if accepted:
            await self._call("/bridge/v1/deliveries", {
                "protocol": "qpet-cooperation-v1", "type": "receipt",
                "taskId": event.get("taskId"), "status": "accepted",
            })
        return {"accepted": bool(accepted)}

    @API("receive", description="接收 Q-PET 转发的 QQ 事件", version="1")
    async def api_receive(self, event: Dict[str, Any]) -> Dict[str, Any]:
        return await self.receive(event)

    @Tool("qpet_lookup", description="让 Q-PET 调用 AstrBot Agent 查询资料")
    async def qpet_lookup(self, task_id: str, query: str, scope: Dict[str, Any]) -> str:
        result = await self._call("/bridge/v1/tools/astrbot", {
            "protocol": "qpet-cooperation-v1", "type": "tool-request", "taskId": task_id,
            "scope": scope, "tool": "astrbot_agent", "arguments": {"query": query},
        })
        return str(result.get("content") or result.get("error") or "")

    async def send_to_platform(self, message: Dict[str, Any], **kwargs: Any) -> Dict[str, Any]:
        """Final QQ sending belongs to Q-PET; this gateway only reports generated text."""
        segments = message.get("raw_message") or []
        text = "".join(str(segment.get("data") or "") for segment in segments if segment.get("type") == "text")
        task_id = str((message.get("message_info", {}).get("additional_config") or {}).get("qpet_task_id") or
                      message.get("message_id") or "")
        await self._call("/bridge/v1/deliveries", {
            "protocol": "qpet-cooperation-v1", "type": "reply", "taskId": task_id,
            "status": "generated", "reply": {"text": text},
        })
        return {"success": True, "external_message_id": task_id}