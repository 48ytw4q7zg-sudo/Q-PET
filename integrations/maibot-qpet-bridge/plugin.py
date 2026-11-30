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
import ipaddress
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
MAX_MEDIA = 4 * 1024 * 1024
MAX_MEDIA_TOTAL = 5 * 1024 * 1024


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
    host_port: int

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
    host_port = int(ports.get("maibotWeb", 8001))
    if any(not 1 <= port <= 65535 for port in (qpet_port, mai_port, host_port)):
        raise ValueError("Invalid Q-PET bridge port.")
    return BridgeSettings(bool(coop["enabled"]), str(coop.get("dialogueAgent", "maibot")),
                          str(coop.get("toolAgent", "astrbot")), token, qpet_port, mai_port,
                          bool(qq["enabled"]), str(coop.get("botQQ") or qq.get("botQQ") or ""),
                          str(coop.get("ownerQQ") or qq.get("ownerQQ") or ""),
                          frozenset(str(x) for x in coop.get("groups", [])), host_port)


def _media_url(value: Any) -> str:
    if not isinstance(value, str) or not value or any(ord(char) < 32 for char in value):
        raise ValueError("Media must be an HTTP(S) URL.")
    uri = urlparse(value)
    if uri.scheme not in {"http", "https"} or not uri.hostname or uri.username or uri.password:
        raise ValueError("Media must be an HTTP(S) URL.")
    host = uri.hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith((".localhost", ".local")):
        raise ValueError("Media cannot use a local address.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        pass  # Q-PET resolves and pins every public DNS address before downloading.
    else:
        if not address.is_global or address.is_multicast:
            raise ValueError("Media cannot use a private address.")
    return value


def _attachment_name(value: Any) -> str:
    name = str(value or "attachment.bin").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(char for char in name if ord(char) >= 32 and ord(char) != 127 and char not in '<>:"|?*').strip(" .")
    return name if 0 < len(name) <= 120 else "file-attachment.bin"


def _binary_media(encoded: Any) -> tuple[str, int]:
    if not isinstance(encoded, str) or not encoded or len(encoded) > (MAX_MEDIA + 2) // 3 * 4:
        raise ValueError("Missing or oversized binary media.")
    raw = base64.b64decode(encoded, validate=True)
    if not raw or len(raw) > MAX_MEDIA:
        raise ValueError("Missing or oversized binary media.")
    return "base64://" + base64.b64encode(raw).decode("ascii"), len(raw)


def outgoing_segments(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert Host components to bounded OneBot segments without local paths."""
    if not isinstance(raw, list) or not 1 <= len(raw) <= 64:
        raise ValueError("Invalid outbound segment count.")
    result: list[dict[str, Any]] = []
    total = 0
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Invalid outbound component.")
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
            payload, size = _binary_media(item.get("binary_data_base64"))
            total += size
            field: dict[str, Any] = {"file": payload}
            if kind == "emoji":
                field["subType"] = 1
            result.append({"type": "record" if kind == "voice" else "image", "data": field})
        elif kind in {"imageurl", "voiceurl", "videourl"}:
            result.append({"type": {"imageurl": "image", "voiceurl": "record", "videourl": "video"}[kind], "data": {"file": _media_url(data)}})
        elif kind in {"file", "fileurl"}:
            details = data if isinstance(data, dict) else {}
            source = details.get("url") or details.get("file") or (data if isinstance(data, str) else "")
            encoded = item.get("binary_data_base64") or details.get("base64") or details.get("base64_data")
            if encoded:
                payload, size = _binary_media(encoded)
                total += size
            elif isinstance(source, str) and source.startswith("base64://"):
                payload, size = _binary_media(source[9:])
                total += size
            else:
                payload = _media_url(source)
            result.append({"type": "file", "data": {"file": payload,
                "name": _attachment_name(details.get("name") or details.get("filename") or item.get("name"))}})
        elif kind == "face":
            face_id = str(data.get("id", "")) if isinstance(data, dict) else str(data or "")
            if not face_id.isdecimal():
                raise ValueError("Invalid QQ face id.")
            result.append({"type": "face", "data": {"id": face_id}})
        else:
            raise ValueError(f"Unsupported outbound Q-PET component: {kind}")
        if total > MAX_MEDIA_TOTAL:
            raise ValueError("Outbound media exceeds the aggregate size limit.")
    if len(json.dumps(result, ensure_ascii=False).encode()) > 8 * 1024 * 1024:
        raise ValueError("Outbound message exceeds the size limit.")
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

    async def _host_file(self, stream_id: str, data: dict[str, Any]) -> str:
        """Consume only the scoped, short-lived ticket supplied by the real Host.

        The pinned Host gateway first calls ensure(file_ref, message.session_id)
        and download_url(file_ref, message.session_id). That enforces ownership;
        this bridge never constructs a ticket or reads a model-selected path.
        """
        settings = await self._reload()
        scope = self._streams.get(stream_id)
        if scope is None or not settings.allows(scope) or self.session is None:
            raise ValueError("The Host file has no currently authorized Q-PET conversation.")
        if not isinstance(data.get("file_ref"), str) or re.fullmatch(r"[0-9a-f]{32}", data["file_ref"]) is None:
            raise ValueError("Invalid Host attachment reference.")
        source = data.get("url")
        if not isinstance(source, str) or any(ord(char) < 32 for char in source):
            raise ValueError("The Host did not provide an attachment transfer ticket.")
        uri = urlparse(source)
        if (uri.scheme != "http" or uri.netloc != f"127.0.0.1:{settings.host_port}" or uri.query or uri.fragment or
                re.fullmatch(r"/api/files/bots/[A-Za-z0-9_-]{1,128}/transfers/[A-Za-z0-9_-]{43}", uri.path) is None):
            raise ValueError("The Host attachment ticket is outside the configured transfer endpoint.")
        size_text = str(data.get("size", ""))
        if not size_text.isascii() or not size_text.isdecimal() or not 1 <= int(size_text) <= MAX_MEDIA:
            raise ValueError("Missing or oversized Host attachment size.")
        expected_size = int(size_text)
        declared_hash = data.get("sha256")
        if declared_hash is not None and (not isinstance(declared_hash, str) or re.fullmatch(r"[0-9a-fA-F]{64}", declared_hash) is None):
            raise ValueError("Invalid Host attachment checksum.")
        async with self.session.get(source, allow_redirects=False, auto_decompress=False,
                                    timeout=aiohttp.ClientTimeout(total=15)) as response:
            if response.status != 200 or response.headers.get("Content-Encoding", "identity") != "identity":
                raise ValueError("The Host attachment transfer failed.")
            if response.content_length is not None and response.content_length != expected_size:
                raise ValueError("The Host attachment size changed.")
            # FileComponent omits sha256; the pinned Host sends its immutable
            # stored digest as ETag, including through the Host's Bot proxy.
            tag = response.headers.get("ETag", "")
            if re.fullmatch(r'"[0-9a-fA-F]{64}"', tag) is None:
                raise ValueError("The Host attachment transfer omitted its checksum.")
            raw = bytearray()
            async for chunk in response.content.iter_chunked(16384):
                raw.extend(chunk)
                if len(raw) > expected_size:
                    raise ValueError("The Host attachment exceeds its declared size.")
        digest = hashlib.sha256(raw).hexdigest()
        if len(raw) != expected_size or digest != tag[1:-1].lower() or declared_hash is not None and digest != declared_hash.lower():
            raise ValueError("The Host attachment does not match its size or checksum.")
        return base64.b64encode(raw).decode("ascii")

    async def _outgoing_segments(self, message: dict[str, Any]) -> list[dict[str, Any]]:
        raw = message.get("raw_message") or []
        if not isinstance(raw, list) or not 1 <= len(raw) <= 64:
            raise ValueError("Invalid outbound segment count.")
        prepared = []
        total = 0
        for item in raw:
            if not isinstance(item, dict):
                raise ValueError("Invalid outbound component.")
            data = item.get("data")
            if item.get("type") == "file" and isinstance(data, dict) and data.get("file_ref"):
                encoded = await self._host_file(str(message.get("session_id") or ""), data)
                total += len(base64.b64decode(encoded, validate=True))
                if total > MAX_MEDIA_TOTAL:
                    raise ValueError("Outbound media exceeds the aggregate size limit.")
                prepared.append({"type": "file", "data": {"name": data.get("name")}, "binary_data_base64": encoded})
            else:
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
            segments = await self._outgoing_segments(message)
            # Upload actions may wait longer than message ACKs. A bounded Host
            # call covers the batch; an expired call never generates a new ID.
            timeout = 180 if any(segment["type"] == "file" for segment in segments) else 30
            result = await self._call("/bridge/v1/deliveries", {"deliveryId": delivery_id, "streamId": stream_id,
                "segments": segments}, timeout=timeout)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, RuntimeError) as exc:
            return {"success": False, "error": "Q-PET send acknowledgement unavailable: " + type(exc).__name__}
        receipts = result.get("receipts") or []
        # Preserve progress even when a later action fails or loses its ACK.
        # Older Q-PET results expose only receipts; derive the file view without
        # turning a file id into a message id or accepting it as proof by itself.
        files = result.get("fileReceipts")
        if files is None:
            files = [receipt for receipt in receipts if isinstance(receipt, dict) and
                     receipt.get("status") == "sent" and receipt.get("action") in {"upload_group_file", "upload_private_file"} and
                     receipt.get("fileId")] if isinstance(receipts, list) else []
        metadata = {"qpet_receipts": receipts, "qq_file_receipts": files,
                    "completed_actions": result.get("completedActions", 0), "total_actions": result.get("totalActions", 0)}
        if result.get("status") != "sent":
            return {"success": False, "error": str(result.get("error") or result.get("status") or "Send not acknowledged."),
                    "metadata": metadata}
        if not isinstance(files, list) or any(not isinstance(receipt, dict) or receipt.get("status") != "sent" or
                receipt.get("action") not in {"upload_group_file", "upload_private_file"} or not receipt.get("fileId") for receipt in files):
            return {"success": False, "error": "Q-PET returned an invalid file receipt."}
        if not desktop and not result.get("qqMessageId") and not (isinstance(receipts, list) and receipts and all(
                isinstance(receipt, dict) and receipt.get("status") == "sent" and
                receipt.get("action") in {"upload_group_file", "upload_private_file"} and receipt.get("fileId") for receipt in receipts)):
            return {"success": False, "error": "Q-PET did not return a verified QQ message or file receipt."}
        external_id = str(result["qqMessageId"]) if result.get("qqMessageId") else message_id if desktop else None
        callbacks = [] if external_id is None or external_id == message_id else [{"name": "message_id_echo", "payload": {
            "content": {"type": "echo", "echo": message_id, "actual_id": external_id}}}]
        return {"success": True, "external_message_id": external_id,
                "metadata": {**metadata, "adapter_callbacks": callbacks}}

    @MessageGateway(name=QQ_GATEWAY, route_type="duplex", platform="qq", scope=ROUTE_SCOPE,
                    description="Q-PET 统一 QQ 收发网关", timeout_ms=190000)
    async def send_qq(self, message: dict[str, Any], route: dict[str, Any] | None = None,
                      metadata: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
        return await self._send(message, route)

    @MessageGateway(name=DESKTOP_GATEWAY, route_type="duplex", platform="qpet_desktop", account_id="qpet", scope=ROUTE_SCOPE,
                    description="Q-PET 桌面对话网关", timeout_ms=190000)
    async def send_desktop(self, message: dict[str, Any], route: dict[str, Any] | None = None,
                           metadata: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
        return await self._send(message, route, desktop=True)


def create_plugin() -> QPetBridgePlugin:
    return QPetBridgePlugin()
