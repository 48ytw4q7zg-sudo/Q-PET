"""Q-PET-scoped native QQ events for the pinned AstrBot aiocqhttp pipeline."""
from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable
from typing import Any

import aiohttp

PROTOCOL = "qpet-astrbot-native-v1"
ROUTE = "/bridge/v1/astrbot/native-event"
ID = re.compile(r"[1-9][0-9]{0,19}\Z")
EVENT_ID = re.compile(r"[a-f0-9]{64}\Z")


def account(value: Any) -> bool:
    return isinstance(value, str) and ID.fullmatch(value) is not None


def checked_envelope(payload: Any) -> tuple[str, dict]:
    if not isinstance(payload, dict) or set(payload) != {"protocol", "eventId", "oneBot"}:
        raise ValueError("Native QQ bridge envelope is invalid.")
    ident, raw = payload["eventId"], payload["oneBot"]
    if payload["protocol"] != PROTOCOL or not isinstance(ident, str) or not EVENT_ID.fullmatch(ident) or not isinstance(raw, dict):
        raise ValueError("Native QQ bridge event identity is invalid.")
    common = {"post_type", "self_id", "user_id", "time"}
    if "group_id" in raw:
        if not account(raw["group_id"]):
            raise ValueError("Native QQ bridge group identity is invalid.")
        common.add("group_id")
    if (not account(raw.get("self_id")) or not account(raw.get("user_id")) or raw["self_id"] == raw["user_id"]
            or raw["user_id"] == "2854196310" or type(raw.get("time")) is not int or raw["time"] <= 0):
        raise ValueError("Native QQ bridge actor or time is invalid.")
    grouped = "group_id" in raw
    if raw.get("post_type") == "message":
        if (set(raw) != common | {"message_type", "sub_type", "message_id", "sender", "message"}
                or raw["message_type"] != ("group" if grouped else "private")
                or raw["sub_type"] != ("normal" if grouped else "friend")
                or not isinstance(raw["message_id"], str) or not re.fullmatch(r"-?[0-9]{1,19}", raw["message_id"])
                or int(raw["message_id"]) == 0):
            raise ValueError("Native QQ bridge message is invalid.")
        sender = raw["sender"]
        if (not isinstance(sender, dict) or set(sender) != {"user_id", "nickname"} or sender["user_id"] != raw["user_id"]
                or not isinstance(sender["nickname"], str) or not 1 <= len(sender["nickname"]) <= 80
                or any(ord(c) < 32 for c in sender["nickname"])):
            raise ValueError("Native QQ bridge sender is invalid.")
        if not isinstance(raw["message"], list) or not 1 <= len(raw["message"]) <= 32:
            raise ValueError("Native QQ bridge message segments are invalid.")
        size = 0
        for segment in raw["message"]:
            if not isinstance(segment, dict) or set(segment) != {"type", "data"} or not isinstance(segment["data"], dict):
                raise ValueError("Native QQ bridge message segment is invalid.")
            data = segment["data"]
            if segment["type"] == "text" and set(data) == {"text"} and isinstance(data["text"], str):
                value = data["text"]
                if "[cq:" in value.lower() or any(ord(c) < 32 and c not in "\n\r\t" for c in value):
                    raise ValueError("Native QQ bridge forbids embedded CQ code.")
                size += len(value)
            elif segment["type"] != "at" or set(data) != {"qq"} or not (data["qq"] == "all" or account(data["qq"])):
                raise ValueError("Native QQ bridge segment type is not supported.")
        if size > 8000:
            raise ValueError("Native QQ bridge message is too large.")
    elif raw.get("post_type") == "notice":
        notice, subtype = raw.get("notice_type"), raw.get("sub_type")
        if (notice, subtype) == ("notify", "poke") and raw.get("target_id") == raw["self_id"]:
            fields = {"target_id", "notice_type", "sub_type"}
        elif grouped and (notice, subtype) in (("group_increase", "approve"), ("group_increase", "invite"), ("group_decrease", "leave")):
            fields = {"notice_type", "sub_type"}
        else:
            raise ValueError("Native QQ bridge notice is not supported.")
        if set(raw) != common | fields:
            raise ValueError("Native QQ bridge notice fields are invalid.")
    else:
        raise ValueError("Native QQ bridge does not accept this post type.")
    return ident, raw


class ScopedBot:
    """No raw OneBot client. Only a single plain-text reply to this event."""
    def __init__(self, raw: dict, reply: Callable) -> None:
        self._group = raw.get("group_id")
        self._actor = raw["user_id"]
        self._bot = raw["self_id"]
        self._reply = reply

    @staticmethod
    def _text(value: Any) -> str:
        if isinstance(value, list) and 1 <= len(value) <= 32:
            if any(not isinstance(item, dict) or set(item) != {"type", "data"} or item["type"] != "text"
                    or not isinstance(item["data"], dict) or set(item["data"]) != {"text"}
                    or not isinstance(item["data"]["text"], str) for item in value):
                raise ValueError("Native QQ bridge only supports plain text replies.")
            value = "".join(item["data"]["text"] for item in value)
        if (not isinstance(value, str) or not value.strip() or len(value) > 2000
                or "[cq:" in value.lower() or any(ord(c) < 32 and c not in "\n\r\t" for c in value)):
            raise ValueError("Native QQ bridge reply is not valid plain text.")
        return value

    async def call_action(self, action: str, **kwargs: Any) -> dict:
        target_key = "group_id" if self._group is not None else "user_id"
        expected_method = "send_group_msg" if self._group is not None else "send_private_msg"
        if (action != expected_method or set(kwargs) - {target_key, "self_id", "message"}
                or str(kwargs.get(target_key)) != (self._group or self._actor)
                or ("self_id" in kwargs and str(kwargs["self_id"]) != self._bot)):
            raise ValueError("Native QQ bridge does not permit this action or destination.")
        return await self._reply(self._text(kwargs.get("message")))

    async def send_group_msg(self, **kwargs: Any) -> dict:
        return await self.call_action("send_group_msg", **kwargs)

    async def send_private_msg(self, **kwargs: Any) -> dict:
        return await self.call_action("send_private_msg", **kwargs)

    async def send(self, event: Any, message: Any, **kwargs: Any) -> dict:
        target_key = "group_id" if self._group is not None else "user_id"
        action = "send_group_msg" if self._group is not None else "send_private_msg"
        if not isinstance(event, dict) or set(kwargs) - {"self_id"}:
            raise ValueError("Native QQ bridge does not permit this event destination.")
        return await self.call_action(action, **{target_key: event.get(target_key), "self_id": kwargs.get("self_id", event.get("self_id")), "message": message})


def native_event(raw: dict, bot: ScopedBot):
    # Use actual pinned AstrBot event/component classes and native OneBot
    # platform metadata so plugin filters and isinstance checks still work.
    from aiocqhttp import Event
    from astrbot.api.event import AstrMessageEvent
    from astrbot.api.message_components import At, AtAll, Plain, Poke
    from astrbot.api.platform import Group, MessageMember, PlatformMetadata
    from astrbot.core.platform.astrbot_message import AstrBotMessage
    from astrbot.core.platform.message_type import MessageType
    from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import AiocqhttpMessageEvent

    class ScopedEvent(AiocqhttpMessageEvent):
        qpet_native_plugins_only = True

        async def send(self, message):
            if not message.chain or any(not isinstance(segment, Plain) for segment in message.chain):
                raise ValueError("Native QQ bridge only supports plain text replies.")
            await bot.send(self.message_obj.raw_message, "".join(segment.text for segment in message.chain))
            await AstrMessageEvent.send(self, message)

    message = AstrBotMessage()
    actor, group = raw["user_id"], raw.get("group_id")
    message.type = MessageType.GROUP_MESSAGE if group else MessageType.FRIEND_MESSAGE
    message.self_id = raw["self_id"]
    message.sender = MessageMember(user_id=actor, nickname=raw.get("sender", {}).get("nickname", actor))
    native = dict(raw)
    for key in ("self_id", "user_id", "group_id", "target_id", "message_id"):
        if key in native:
            native[key] = int(native[key])
    if "sender" in native:
        native["sender"] = dict(native["sender"], user_id=int(actor))
    message.raw_message = Event(native)
    message.timestamp = raw["time"]
    message.session_id = group or actor
    if group:
        message.group = Group(group)
        message.group_id = group
    if raw["post_type"] == "message":
        message.message_id = raw["message_id"]
        message.message = [Plain(item["data"]["text"]) if item["type"] == "text"
                           else AtAll() if item["data"]["qq"] == "all" else At(qq=item["data"]["qq"])
                           for item in raw["message"]]
        message.message_str = "".join(item["data"]["text"] for item in raw["message"] if item["type"] == "text")
    else:
        message.message_id = f'{raw["notice_type"]}:{raw["sub_type"]}:{actor}:{raw["time"]}'
        message.message = [Poke(id=raw["target_id"])] if raw.get("target_id") else [Plain("")]
        message.message_str = ""
    event = ScopedEvent(message.message_str, message,
        PlatformMetadata("aiocqhttp", "Q-PET authorized OneBot v11", "qpet-suite-qq",
            support_streaming_message=False, support_proactive_message=False),
        message.session_id, bot)
    event.set_extra("_api_key_allow_admin_role", False)
    return event


class NativeEventPoller:
    def __init__(self, queue: asyncio.Queue, connection: Callable) -> None:
        self.queue = queue
        self.connection = connection

    async def run(self) -> None:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5), trust_env=False) as client:
            while True:
                wait = 2.0
                try:
                    current = await asyncio.to_thread(self.connection)
                    if current is not None and not self.queue.full() and self.queue.qsize() < 128:
                        home, token = current
                        wait = 0.5
                        async with client.get(home + ROUTE, headers={"Authorization": "Bearer " + token},
                                              allow_redirects=False) as response:
                            if response.status == 200:
                                payload = await _bounded_json(response, 80_000)
                                ident, raw = checked_envelope(payload)
                                async def reply(text, event_id=ident):
                                    return await self.reply(client, event_id, text)
                                self.queue.put_nowait(native_event(raw, ScopedBot(raw, reply)))
                except (OSError, ValueError, KeyError, ImportError, aiohttp.ClientError, asyncio.TimeoutError, asyncio.QueueFull):
                    # Best effort, no event replay or raw diagnostics.
                    wait = 2.0
                await asyncio.sleep(wait)

    async def reply(self, client: aiohttp.ClientSession, event_id: str, text: str) -> dict:
        current = await asyncio.to_thread(self.connection)
        if current is None:
            raise ValueError("Native QQ bridge is disabled.")
        home, token = current
        async with client.post(home + ROUTE + "/reply", headers={"Authorization": "Bearer " + token},
                               json={"protocol": PROTOCOL, "eventId": event_id, "text": text},
                               allow_redirects=False, timeout=aiohttp.ClientTimeout(total=15)) as response:
            payload = await _bounded_json(response, 12_000)
            if (response.status != 200 or not isinstance(payload, dict) or payload.get("ok") is not True
                    or type(payload.get("receipt")) is not int or payload["receipt"] == 0):
                raise ValueError("Q-PET did not confirm native QQ event delivery. No automatic retry.")
            return {"message_id": payload["receipt"]}


async def _bounded_json(response: aiohttp.ClientResponse, maximum: int) -> Any:
    data = bytearray()
    async for part in response.content.iter_chunked(8_192):
        data.extend(part)
        if len(data) > maximum:
            raise ValueError("Native QQ bridge response exceeds its bound.")
    return json.loads(data)
