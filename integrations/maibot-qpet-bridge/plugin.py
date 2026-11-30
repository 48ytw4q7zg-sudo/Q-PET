"""Real MaiBot duplex gateways and scoped Agent tools for Q-PET.

The plugin uses only the pinned public SDK. The HTTP listener receives trusted
Q-PET events; delivery callbacks return success only after Q-PET's actual send
receipt. A message's identity comes from its Host-created session.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import time

from aiohttp import web
from maibot_sdk import ConfigWidget, ConfigWidgetState, MaiBotPlugin, MessageGateway, Tool

import aiohttp

PROTOCOL = "qpet-cooperation-v1"
QQ_GATEWAY = "qpet_cooperation_gateway"
DESKTOP_GATEWAY = "qpet_desktop_gateway"
ROUTE_SCOPE = "qpet-cooperation"
MAX_MEDIA = 5 * 1024 * 1024
MAX_FILE = 4 * 1024 * 1024


@dataclass(frozen=True)
class BridgeSettings:
    enabled: bool
    dialogue_agent: str
    tool_agent: str
    token: str
    qpet_port: int
    mai_port: int
    qq_enabled: bool
    bot_qq: str
    owner_qq: str
    groups: frozenset[str]
    mai_web_port: int = 8001

    @property
    def home(self) -> str:
        return f"http://127.0.0.1:{self.qpet_port}"

    def allows(self, scope: dict[str, Any]) -> bool:
        if not self.enabled or self.dialogue_agent != "maibot":
            return False
        kind, target, bot = scope.get("kind"), str(scope.get("id", "")), str(scope.get("botQQ", ""))
        if kind == "desktop":
            return target == "desktop" and bot == "qpet"
        if not self.qq_enabled or not self.bot_qq or bot != self.bot_qq:
            return False
        return (kind == "group" and target in self.groups) or (
            kind == "private" and bool(self.owner_qq) and target == self.owner_qq and target != bot
        )


def load_settings() -> BridgeSettings:
    path = os.environ.get("Q_PET_SUITE_CONFIG")
    if not path:
        root = os.environ.get("Q_PET_SUITE_ROOT")
        if not root:
            raise ValueError("Q_PET_SUITE_CONFIG is required; launch MaiBot from Q-PET.")
        path = str(Path(root) / "config" / "suite.json")
    target = Path(path)
    if target.stat().st_size > 1024 * 1024:
        raise ValueError("Q-PET private configuration is too large.")
    value = json.loads(target.read_text(encoding="utf-8-sig"))
    coop, qq, ports = value["cooperation"], value["qq"], value["ports"]
    token = str(coop.get("bridgeToken", ""))
    if len(token) < 32:
        raise ValueError("Q-PET bridge token has not been generated.")
    qpet_port, mai_port = int(ports.get("qpetBridge", 17670)), int(ports.get("maiBridge", 17671))
    mai_web_port = int(ports.get("maibotWeb", 8001))
    if not all(1 <= port <= 65535 for port in (qpet_port, mai_port, mai_web_port)):
        raise ValueError("Invalid Q-PET bridge port.")
    return BridgeSettings(bool(coop["enabled"]), str(coop.get("dialogueAgent", "maibot")),
                          str(coop.get("toolAgent", "astrbot")), token, qpet_port, mai_port,
                          bool(qq["enabled"]), str(coop.get("botQQ") or qq.get("botQQ") or ""),
                          str(coop.get("ownerQQ") or qq.get("ownerQQ") or ""),
                          frozenset(str(x) for x in coop.get("groups", [])), mai_web_port)


def outgoing_segments(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert Host components to bounded OneBot segments without local paths."""
    result: list[dict[str, Any]] = []
    for item in raw:
        kind, data = item.get("type"), item.get("data")
        if kind == "text":
            result.append({"type": "text", "data": {"text": str(data or "")}})
        elif kind == "at":
            target = str(data.get("target_user_id", "")) if isinstance(data, dict) else ""
            if not target.isdecimal():
                raise ValueError("An @ target must be an individual QQ number.")
            result.append({"type": "at", "data": {"qq": target}})
        elif kind == "reply":
            target = str(data.get("target_message_id", "")) if isinstance(data, dict) else str(data or "")
            if not target or len(target) > 128:
                raise ValueError("Missing platform reply message id.")
            result.append({"type": "reply", "data": {"id": target}})
        elif kind in {"image", "emoji", "voice"}:
            encoded = str(item.get("binary_data_base64") or "")
            if not encoded or len(encoded) > MAX_MEDIA * 4 // 3 + 4:
                raise ValueError("Missing or oversized binary media.")
            base64.b64decode(encoded, validate=True)
            field: dict[str, Any] = {"file": "base64://" + encoded}
            if kind == "emoji":
                field["subType"] = 1
            result.append({"type": "record" if kind == "voice" else "image", "data": field})
        elif kind in {"imageurl", "voiceurl", "videourl"}:
            uri = urlparse(str(data or ""))
            if uri.scheme not in {"http", "https"} or not uri.hostname or uri.username or uri.password:
                raise ValueError("Media must be an HTTP(S) URL.")
            result.append({"type": {"imageurl": "image", "voiceurl": "record", "videourl": "video"}[kind], "data": {"file": str(data)}})
        elif kind == "file" and isinstance(data, dict):
            encoded = str(data.get("base64") or "")
            if encoded:
                if len(encoded) > (MAX_FILE + 2) // 3 * 4:
                    raise ValueError("File exceeds 4 MiB.")
                binary = base64.b64decode(encoded, validate=True)
                if not binary or len(binary) > MAX_FILE:
                    raise ValueError("File is empty or exceeds 4 MiB.")
                source = "base64://" + encoded
            else:
                source = str(data.get("url") or "")
                uri = urlparse(source)
                if uri.scheme not in {"http", "https"} or not uri.hostname or uri.username or uri.password:
                    raise ValueError("File needs bytes or a public download URL; disk paths are not accepted.")
            result.append({"type": "file", "data": {"file": source, "name": str(data.get("name") or "file-attachment.bin")}})
        elif kind == "face":
            face_id = str(data.get("id", "")) if isinstance(data, dict) else str(data or "")
            if not face_id.isdecimal():
                raise ValueError("Invalid QQ face id.")
            result.append({"type": "face", "data": {"id": face_id}})
        else:
            raise ValueError(f"Unsupported outbound Q-PET component: {kind}")
    if not result or len(result) > 128:
        raise ValueError("Invalid outbound segment count.")
    return result


class QPetBridgePlugin(MaiBotPlugin):
    config_model = None
    config_widgets = [ConfigWidget(id="status", kind="status", label="Q-PET 协作桥")]

    def __init__(self) -> None:
        super().__init__()
        self.session: aiohttp.ClientSession | None = None
        self.worker: asyncio.Task[None] | None = None
        self.runner: web.AppRunner | None = None
        self.ready = False
        self.status = "等待 Q-PET 连接"
        self._streams: dict[str, dict[str, Any]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._seen: dict[str, tuple[str, dict[str, Any]]] = {}
        self._settings: BridgeSettings | None = None

    async def on_load(self) -> None:
        self._settings = await asyncio.to_thread(load_settings)
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=190), trust_env=False)
        app = web.Application(client_max_size=8 * 1024 * 1024)
        app.router.add_post("/bridge/v1/events", self._receive_http)
        self.runner = web.AppRunner(app, access_log=None)
        await self.runner.setup()
        try:
            await web.TCPSite(self.runner, "127.0.0.1", self._settings.mai_port).start()
        except BaseException:
            await self.runner.cleanup()
            await self.session.close()
            raise
        self.worker = asyncio.create_task(self._connect(), name="qpet-bridge-heartbeat")

    async def on_unload(self) -> None:
        if self.worker:
            self.worker.cancel()
            try:
                await self.worker
            except asyncio.CancelledError:
                pass
        await self._set_ready(False)
        if self.runner:
            await self.runner.cleanup()
        if self.session:
            await self.session.close()
            self.session = None

    async def get_config_widget_state(self) -> dict[str, ConfigWidgetState]:
        return {"status": ConfigWidgetState(text=self.status, tone="success" if self.ready else "neutral")}

    async def on_config_update(self, scope: str, config_data: dict[str, Any], version: str) -> None:
        """Required Host lifecycle hook; credentials stay in Q-PET's private file."""
        await self._reload()
        await self._set_ready(self.ready)

    async def _reload(self) -> BridgeSettings:
        self._settings = await asyncio.to_thread(load_settings)
        return self._settings

    async def _call(self, path: str, body: dict[str, Any], *, timeout: float = 30) -> dict[str, Any]:
        settings = await self._reload()
        if self.session is None:
            raise RuntimeError("Q-PET bridge session is not open.")
        async with self.session.post(settings.home + path, json={"protocol": PROTOCOL, **body},
                                     headers={"Authorization": "Bearer " + settings.token},
                                     timeout=aiohttp.ClientTimeout(total=timeout), allow_redirects=False) as response:
            if not 200 <= response.status < 300:
                raise RuntimeError(f"Q-PET bridge HTTP {response.status}")
            payload = bytearray()
            async for chunk in response.content.iter_chunked(16384):
                payload.extend(chunk)
                if len(payload) > 512 * 1024:
                    raise ValueError("Q-PET bridge response is too large.")
            value = json.loads(payload)
            if not isinstance(value, dict):
                raise ValueError("Q-PET bridge response must be an object.")
            return value

    async def _set_ready(self, ready: bool) -> None:
        settings = self._settings
        active = bool(ready and settings and settings.enabled and settings.dialogue_agent == "maibot")
        desktop = await self.ctx.gateway.update_state(
            gateway_name=DESKTOP_GATEWAY, ready=active, platform="qpet_desktop", account_id="qpet",
            scope=ROUTE_SCOPE, metadata={"bridge": PROTOCOL},
        )
        qq = await self.ctx.gateway.update_state(
            gateway_name=QQ_GATEWAY, ready=bool(active and settings and settings.qq_enabled and settings.bot_qq),
            platform="qq", account_id=settings.bot_qq if settings else "", scope=ROUTE_SCOPE,
            metadata={"bridge": PROTOCOL},
        )
        self.ready = bool(active and desktop and (qq or not settings or not settings.qq_enabled))

    async def _connect(self) -> None:
        while True:
            try:
                reply = await self._call("/bridge/v1/handshake", {}, timeout=5)
                if not reply.get("ok") or reply.get("protocol") != PROTOCOL:
                    raise ValueError("Q-PET handshake protocol mismatch.")
                await self._set_ready(True)
                self.status = "Q-PET 双工网关已连接" if self.ready else "当前未选择 MaiBot 对话引擎"
            except Exception as exc:
                self.status = "等待 Q-PET：" + type(exc).__name__
                self.ready = False
                try:
                    await self._set_ready(False)
                except Exception:
                    # The Host can be restarting too; continue the heartbeat
                    # instead of silently losing the background reconnect task.
                    self.status = "等待 Q-PET 和 MaiBot Host 恢复连接"
            await asyncio.sleep(5)

    async def _receive_http(self, request: web.Request) -> web.Response:
        settings = await self._reload()
        auth = request.headers.get("Authorization", "")
        if (request.remote not in {"127.0.0.1", "::1"} or "Origin" in request.headers or
                not hmac.compare_digest(auth.encode(), ("Bearer " + settings.token).encode())):
            raise web.HTTPUnauthorized()
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        if not self.ready:
            return web.json_response({"accepted": False, "error": "MaiBot gateway is not ready."}, status=503)
        try:
            body = await request.json()
            if not isinstance(body, dict) or body.get("protocol") != PROTOCOL:
                raise ValueError("Unsupported Q-PET protocol.")
            return web.json_response(await self.receive(body))
        except (ValueError, KeyError, TypeError):
            return web.json_response({"accepted": False, "error": "Invalid Q-PET event or media."}, status=400)

    async def _open_stream(self, scope: dict[str, Any]) -> str:
        settings = await self._reload()
        if not settings.allows(scope):
            raise ValueError("Conversation is outside the Q-PET permission scope.")
        kind, target = scope["kind"], str(scope["id"])
        desktop = kind == "desktop"
        reply = await self.ctx.chat.open_session(
            platform="qpet_desktop" if desktop else "qq", chat_type="group" if kind == "group" else "private",
            user_id=target if kind != "group" else "", group_id=target if kind == "group" else "",
            account_id="qpet" if desktop else str(scope["botQQ"]), scope=ROUTE_SCOPE,
        )
        if not isinstance(reply, dict) or not reply.get("success"):
            raise ValueError("MaiBot could not open the actual conversation.")
        stream_id = str(reply.get("stream_id") or reply.get("session_id") or "")
        if not stream_id:
            raise ValueError("MaiBot did not return a conversation id.")
        bound = await self._call("/bridge/v1/streams/bind", {"scope": scope, "streamId": stream_id})
        if not bound.get("ok"):
            raise ValueError("Q-PET rejected the conversation binding.")
        self._streams[stream_id] = dict(scope)
        return stream_id

    async def _media(self, data: dict[str, Any]) -> str:
        source = str(data.get("url") or data.get("file") or "")
        if source.startswith("base64://"):
            encoded = source.removeprefix("base64://")
            if len(encoded) > MAX_MEDIA * 4 // 3 + 4:
                raise ValueError("Media is too large.")
            base64.b64decode(encoded, validate=True)
            return encoded
        uri = urlparse(source)
        host = (uri.hostname or "").lower()
        # QQ media URLs may carry short-lived rkeys. Never log them or permit
        # arbitrary local file/HTTP reads through a received QQ message.
        domains = ("qq.com", "qpic.cn", "qlogo.cn", "gtimg.cn", "gtimg.com")
        if (uri.scheme not in {"https", "http"} or uri.username or uri.password or
                not any(host == d or host.endswith("." + d) for d in domains)):
            raise ValueError("Only QQ CDN media or bounded base64 is accepted.")
        assert self.session is not None
        async with self.session.get(source, allow_redirects=False, timeout=aiohttp.ClientTimeout(total=15)) as response:
            if response.status != 200 or (response.content_length or 0) > MAX_MEDIA:
                raise ValueError("QQ media download was rejected.")
            media = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                media.extend(chunk)
                if len(media) > MAX_MEDIA:
                    raise ValueError("QQ media is too large.")
            return base64.b64encode(media).decode("ascii")

    async def _incoming_segments(self, event: dict[str, Any]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        segments = event.get("segments") or [{"type": "text", "data": {"text": str(event.get("text") or "")}}]
        if not isinstance(segments, list) or len(segments) > 128:
            raise ValueError("Invalid OneBot segment count.")
        for item in segments:
            kind, data = item.get("type"), item.get("data") or {}
            if not isinstance(data, dict):
                raise ValueError("Expected OneBot segment object data.")
            if kind == "text":
                result.append({"type": "text", "data": str(data.get("text") or "")})
            elif kind == "at":
                result.append({"type": "at", "data": {"target_user_id": str(data.get("qq") or "")}})
            elif kind == "reply":
                result.append({"type": "reply", "data": {"target_message_id": str(data.get("id") or "")}})
            elif kind == "face":
                result.append({"type": "text", "data": "[QQ 表情 " + str(data.get("id") or "") + "]"})
            elif kind in {"image", "record"}:
                result.append({"type": "voice" if kind == "record" else "image", "data": "",
                               "binary_data_base64": await self._media(data)})
            else:
                result.append({"type": "text", "data": "[暂未转换的 QQ 消息类型：" + str(kind) + "]"})
        return result

    async def receive(self, event: dict[str, Any]) -> dict[str, Any]:
        """Open a real Host conversation, then route an event without waiting for a reply."""
        scope = event.get("scope")
        if not isinstance(scope, dict) or not (await self._reload()).allows(scope):
            raise ValueError("Scope is not authorized.")
        task_id = str(event.get("taskId") or "")
        if not task_id or len(task_id) > 128:
            raise ValueError("Invalid event id.")
        fingerprint = hashlib.sha256(json.dumps(event, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        scope_key = str(scope["botQQ"]) + ":" + str(scope["kind"]) + ":" + str(scope["id"])
        lock = self._locks.setdefault(scope_key, asyncio.Lock())
        async with lock:
            if task_id in self._seen:
                previous, reply = self._seen[task_id]
                if previous != fingerprint:
                    raise ValueError("Event id already belongs to another payload.")
                return reply
            if len(self._seen) >= 4096:
                # Q-PET owns the durable rolling deduplication record; the
                # plugin additionally keeps the most recent 4096 accepted ids.
                self._seen.pop(next(iter(self._seen)))
            stream_id = await self._open_stream(scope)
            if event.get("type") == "proactive":
                result = await self.ctx.maisaka.proactive.trigger(stream_id, str(event.get("text") or ""),
                    reason="Q-PET authorized proactive schedule", metadata={"qpet_task_id": task_id})
                accepted = isinstance(result, dict) and result.get("success") is True
            else:
                sender = event.get("sender") or {}
                desktop = scope["kind"] == "desktop"
                # Q-PET's desktop speaker is a display label (for example “你”),
                # whereas the Host adapter policy and actual private session
                # use the canonical desktop identity from the authorized scope.
                sender_id = scope["id"] if desktop else sender.get("qq") or scope["id"]
                info: dict[str, Any] = {"user_info": {"user_id": str(sender_id),
                    "user_nickname": str(sender.get("nickname") or "Q-PET 用户"), "user_cardname": None},
                    "additional_config": {"platform_io_target_group_id" if scope["kind"] == "group" else "platform_io_target_user_id": str(scope["id"])}}
                if scope["kind"] == "group":
                    info["group_info"] = {"group_id": str(scope["id"]), "group_name": str(scope["id"])}
                segments = await self._incoming_segments(event)
                addressed = bool(event.get("addressed") or event.get("replyToSelf") or desktop)
                message = {"platform": "qpet_desktop" if desktop else "qq", "account_id": str(scope["botQQ"]),
                    "scope": ROUTE_SCOPE, "session_id": stream_id, "message_id": str(event.get("messageId") or task_id),
                    "timestamp": str(float(event.get("timestamp") or time.time())), "message_info": info,
                    "raw_message": segments, "is_mentioned": addressed, "is_at": addressed,
                    "is_picture": any(x["type"] == "image" for x in segments), "is_emoji": False,
                    "is_command": False, "is_notify": False,
                    "processed_plain_text": str(event.get("text") or ""), "display_message": str(event.get("text") or "")}
                accepted = await self.ctx.gateway.route_message(DESKTOP_GATEWAY if desktop else QQ_GATEWAY, message,
                    external_message_id=message["message_id"], dedupe_key=task_id)
            reply = {"accepted": bool(accepted), "streamId": stream_id}
            self._seen[task_id] = (fingerprint, reply)
            return reply

    @Tool("qpet_lookup", description="调用 AstrBot 完整 Agent 查询资料或执行已配置的工具，并把结果交回当前会话。",
          parameters={"type": "object", "properties": {"query": {"type": "string", "description": "需要查询或执行的具体任务"}},
                      "required": ["query"], "additionalProperties": False},
          platforms=["qq", "qpet_desktop"], timeout_ms=190000)
    async def qpet_lookup(self, query: str, **kwargs: Any) -> dict[str, Any]:
        settings = await self._reload()
        if settings.tool_agent != "astrbot":
            return {"success": False, "error": "Q-PET 未启用 AstrBot 工具引擎。"}
        trusted = kwargs.get("_qpet_context")
        if not isinstance(trusted, dict) or not trusted.get("stream_id"):
            return {"success": False, "error": "Q-PET 工具缺少 Host 注入的可信会话，请使用本仓库构建的 MaiBot。"}
        stream_id = str(trusted["stream_id"])
        call_id = str(trusted.get("call_id") or uuid4().hex)
        task_id = hashlib.sha256((stream_id + "\n" + call_id).encode()).hexdigest()
        try:
            result = await self._call("/bridge/v1/tools/astrbot", {"taskId": task_id, "streamId": stream_id, "query": query}, timeout=185)
            return {"success": bool(result.get("ok")), "content": str(result.get("content") or ""), "error": result.get("error")}
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, RuntimeError) as exc:
            return {"success": False, "error": "AstrBot 协作调用失败：" + type(exc).__name__}

    async def _outgoing(self, raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # The Host plugin driver validates file_ref ownership against the actual
        # stream and supplies a short-lived transfer URL. Only that exact local
        # API is allowed here; paths and arbitrary localhost downloads are not.
        settings = await self._reload()
        prepared = []
        total = 0
        async with asyncio.timeout(8):
            for original in raw:
                item = dict(original)
                data = item.get("data")
                if item.get("type") == "file" and isinstance(data, dict) and data.get("file_ref"):
                    source = str(data.get("url") or "")
                    uri = urlparse(source)
                    if (not re.fullmatch(r"[a-f0-9]{32}", str(data["file_ref"])) or
                            uri.scheme != "http" or uri.hostname != "127.0.0.1" or uri.port != settings.mai_web_port or
                            uri.username or uri.password or uri.query or uri.fragment or
                            not re.fullmatch(r"/api/files/bots/[A-Za-z0-9_-]{1,64}/transfers/[A-Za-z0-9_-]{40,128}", uri.path)):
                        raise ValueError("File reference has no valid Host-issued transfer URL.")
                    if self.session is None:
                        raise RuntimeError("Q-PET bridge session is not open.")
                    async with self.session.get(source, allow_redirects=False) as response:
                        if response.status != 200 or (response.content_length or 0) > MAX_FILE:
                            raise ValueError("Host file transfer was rejected or exceeds 4 MiB.")
                        binary = bytearray()
                        async for chunk in response.content.iter_chunked(16384):
                            binary.extend(chunk)
                            if len(binary) > MAX_FILE or total + len(binary) > MAX_MEDIA:
                                raise ValueError("Host file transfer exceeds the delivery limit.")
                    if not binary:
                        raise ValueError("Host file transfer is empty.")
                    total += len(binary)
                    item["data"] = {"name": str(data.get("name") or "file-attachment.bin"),
                                    "base64": base64.b64encode(binary).decode("ascii")}
                prepared.append(item)
        return outgoing_segments(prepared)

    async def _send(self, message: dict[str, Any], route: dict[str, Any] | None, *, desktop: bool = False) -> dict[str, Any]:
        stream_id = str(message.get("session_id") or "")
        message_id = str(message.get("message_id") or "")
        if not stream_id or not message_id:
            return {"success": False, "error": "Missing Host conversation or outbound message id."}
        # The Host-generated session id is resolved by Q-PET's persisted binding;
        # recipient numbers supplied inside generated message text are ignored.
        if route and route.get("scope") != ROUTE_SCOPE:
            return {"success": False, "error": "Outbound gateway scope does not belong to Q-PET."}
        delivery_id = hashlib.sha256((stream_id + "\n" + message_id).encode()).hexdigest()
        try:
            result = await self._call("/bridge/v1/deliveries", {"deliveryId": delivery_id, "streamId": stream_id,
                "segments": await self._outgoing(message.get("raw_message") or [])}, timeout=65)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, RuntimeError) as exc:
            return {"success": False, "error": "Q-PET send acknowledgement unavailable: " + type(exc).__name__}
        files = result.get("fileReceipts") or []
        metadata = {"qpet_receipts": result.get("receipts") or [], "qq_file_receipts": files,
                    "completed_actions": result.get("completedActions", 0), "total_actions": result.get("totalActions", 0)}
        if result.get("status") != "sent":
            return {"success": False, "error": str(result.get("error") or result.get("status") or "Send not acknowledged."),
                    "metadata": metadata}
        if not isinstance(files, list) or any(not isinstance(item, dict) or not item.get("fileId") for item in files):
            return {"success": False, "error": "Invalid Q-PET file receipt."}
        if not desktop and result.get("qqMessageId") is None and not files:
            return {"success": False, "error": "QQ delivery has neither a message receipt nor a file receipt."}
        external_id = str(result.get("qqMessageId") or (message_id if desktop else ""))
        callbacks = [] if not external_id or external_id == message_id else [{"name": "message_id_echo", "payload": {
            "content": {"type": "echo", "echo": message_id, "actual_id": external_id}}}]
        return {"success": True, "external_message_id": external_id, "metadata": {**metadata, "adapter_callbacks": callbacks}}

    @MessageGateway(name=QQ_GATEWAY, route_type="duplex", platform="qq", scope=ROUTE_SCOPE,
                    description="Q-PET 统一 QQ 收发网关", timeout_ms=75000)
    async def send_qq(self, message: dict[str, Any], route: dict[str, Any] | None = None,
                      metadata: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
        return await self._send(message, route)

    @MessageGateway(name=DESKTOP_GATEWAY, route_type="duplex", platform="qpet_desktop", account_id="qpet", scope=ROUTE_SCOPE,
                    description="Q-PET 桌面对话网关", timeout_ms=75000)
    async def send_desktop(self, message: dict[str, Any], route: dict[str, Any] | None = None,
                           metadata: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
        return await self._send(message, route, desktop=True)


def create_plugin() -> QPetBridgePlugin:
    return QPetBridgePlugin()
