"""Private, durable late-message outbox for the Q-PET WebChat owner only."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time
from typing import Any, Callable
from urllib.parse import unquote, urlsplit

import aiohttp

from .safe_http import fetch_public

PROTOCOL = "qpet-cooperation-v1"
MAX_MEDIA_BYTES = 5 * 1024 * 1024
MAX_DELIVERY_BYTES = 7 * 1024 * 1024
MAX_PENDING = 64
TERMINAL = frozenset(("sent", "failed", "uncertain"))
SESSION_RE = re.compile(r"qpet-[A-Za-z0-9_-]{1,123}\Z")
DELIVERY_RE = re.compile(r"astr-late-[a-f0-9]{32}\Z")


def trusted_session(actual: str, key_id: str) -> str:
    prefix = "webchat!api_key:" + key_id + "!"
    if not isinstance(actual, str) or not actual.startswith(prefix):
        raise ValueError("This tool is restricted to Q-PET Agent sessions.")
    session_id = actual[len(prefix):]
    if not SESSION_RE.fullmatch(session_id):
        raise ValueError("Invalid Q-PET Agent session.")
    return session_id


def _has_media_signature(data: bytes, kind: str) -> bool:
    if kind == "image":
        return data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a")) or data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if kind == "record":
        return data.startswith((b"OggS", b"ID3", b"fLaC", b"#!SILK_V3", b"\x02#!SILK_V3")) or data[:4] == b"RIFF" and data[8:12] == b"WAVE" or len(data) >= 2 and data[0] == 0xff and data[1] & 0xe0 == 0xe0
    return data.startswith(b"\x1a\x45\xdf\xa3") or data[4:8] == b"ftyp"


def _read_confined(path: str, roots: tuple[Path, ...]) -> bytes:
    raw = path
    if raw.startswith("file:"):
        parsed = urlsplit(raw)
        if parsed.netloc not in ("", "localhost"):
            raise ValueError("Network file locations are not supported.")
        raw = unquote(parsed.path)
        if os.name == "nt" and re.match(r"^/[A-Za-z]:/", raw):
            raw = raw[1:]
    file = Path(raw)
    if not file.is_absolute():
        raise ValueError("Media must have an absolute managed output path.")
    resolved = file.resolve(strict=True)
    if not any(resolved.is_relative_to(root.resolve(strict=True)) for root in roots if root.exists()):
        raise ValueError("Media is outside managed attachment or temporary directories.")
    info = resolved.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_MEDIA_BYTES:
        raise ValueError("Invalid or oversized media file.")
    # Recheck the opened descriptor. A symlink escape is rejected before open;
    # a replaced pathname cannot silently become a device or oversized file.
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(resolved, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or opened.st_size > MAX_MEDIA_BYTES or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
            raise ValueError("Media changed before it could be read.")
        data = stream.read(MAX_MEDIA_BYTES + 1)
    if not data or len(data) > MAX_MEDIA_BYTES:
        raise ValueError("Empty or oversized media file.")
    return data


async def _media(component: Any, kind: str, roots: tuple[Path, ...]) -> str:
    # Do not invoke upstream convert_to_* or File.file: those helpers can
    # download arbitrary URLs or read arbitrary local paths before validation.
    values = vars(component)
    source = values.get("url") or values.get("file_") or values.get("file") or values.get("path") or ""
    if not isinstance(source, str) or not source:
        raise ValueError("Missing media source.")
    if source.startswith("base64://"):
        encoded = source[9:]
        if len(encoded) > (MAX_MEDIA_BYTES + 2) // 3 * 4:
            raise ValueError("Media exceeds the size limit.")
        data = base64.b64decode(encoded, validate=True)
    elif source.startswith(("https://", "http://")):
        accepted = ("image/",) if kind == "image" else ("audio/", "application/ogg", "application/octet-stream") if kind == "record" else ("video/", "application/octet-stream") if kind == "video" else ("application/", "text/", "image/", "audio/", "video/")
        response = await fetch_public(source, limit=MAX_MEDIA_BYTES, accepted_types=accepted)
        data = response.body
    else:
        data = await asyncio.to_thread(_read_confined, source, roots)
    if not data or len(data) > MAX_MEDIA_BYTES or kind != "file" and not _has_media_signature(data, kind):
        raise ValueError("Media content does not match its declared type.")
    return "base64://" + base64.b64encode(data).decode("ascii")


async def normalize_chain(chain: Any, roots: tuple[Path, ...]) -> list[dict]:
    if getattr(chain, "type", None) in ("reasoning", "tool_call", "tool_call_result", "agent_stats"):
        raise ValueError("Internal Agent output cannot be delivered as a message.")
    components = getattr(chain, "chain", None)
    if not isinstance(components, list) or not 1 <= len(components) <= 64:
        raise ValueError("Invalid or oversized message chain.")
    segments: list[dict] = []
    for component in components:
        kind = type(component).__name__
        if kind == "Plain":
            text = component.text
            if not isinstance(text, str) or len(text) > 65536:
                raise ValueError("Invalid or oversized message text.")
            if text:
                segments.append({"type": "text", "data": {"text": text}})
        elif kind in ("Image", "Record", "Video"):
            segment_type = {"Image": "image", "Record": "record", "Video": "video"}[kind]
            segments.append({"type": segment_type, "data": {"file": await _media(component, segment_type, roots)}})
        elif kind == "File":
            name = str(getattr(component, "name", "") or "attachment").replace("\\", "/").rsplit("/", 1)[-1]
            if name in ("", ".", "..") or len(name) > 200 or any(ord(char) < 32 for char in name):
                raise ValueError("Invalid attachment name.")
            segments.append({"type": "file", "data": {"file": await _media(component, "file", roots), "name": name}})
        elif kind == "Face" and str(component.id).isdigit():
            segments.append({"type": "face", "data": {"id": str(component.id)}})
        elif kind == "At" and re.fullmatch(r"[0-9]{1,20}", str(component.qq)):
            segments.append({"type": "at", "data": {"qq": str(component.qq)}})
        else:
            # Native WebChat reply IDs do not identify OneBot messages. Mass
            # mentions, actions and unknown component types must not be
            # silently converted into privileged operations.
            raise ValueError("This delayed message component is not supported.")
    if not segments or len(json.dumps(segments, ensure_ascii=False).encode()) > MAX_DELIVERY_BYTES:
        raise ValueError("Empty or oversized delayed message.")
    return segments


class DeliveryOutbox:
    """Retry a delivery ID, never the Agent/tool that produced the message."""
    def __init__(self, directory: Path, connection: Callable[[], tuple[str, str, str]]) -> None:
        self.directory = directory
        self.connection = connection
        self.entries: dict[str, dict] = {}
        self.lock = asyncio.Lock()
        self.wake = asyncio.Event()
        self.worker: asyncio.Task | None = None
        self.last_status = "idle"

    async def start(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        for file in self.directory.glob("astr-late-*.json"):
            if file.is_symlink() or file.stat().st_size > MAX_DELIVERY_BYTES + 8192:
                raise ValueError("Invalid delayed-delivery journal.")
            entry = json.loads(file.read_text(encoding="utf-8"))
            ident = entry.get("deliveryId", "")
            if not DELIVERY_RE.fullmatch(ident) or file.stem != ident or not SESSION_RE.fullmatch(entry.get("sessionId", "")):
                raise ValueError("Invalid delayed-delivery journal identity.")
            if entry.get("status") not in TERMINAL | {"pending", "submitting", "verifying"}:
                raise ValueError("Invalid delayed-delivery journal status.")
            if entry["status"] not in TERMINAL:
                body = entry.get("body")
                if (not isinstance(body, dict) or body.get("deliveryId") != ident
                        or body.get("sessionId") != entry["sessionId"] or body.get("protocol") != PROTOCOL
                        or hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest() != entry.get("fingerprint")):
                    raise ValueError("Delayed-delivery journal payload does not match its identity.")
            if entry["status"] == "submitting":
                entry["status"] = "verifying"
            self.entries[ident] = entry
        self.worker = asyncio.create_task(self._run(), name="qpet-astrbot-delayed-outbox")
        self.wake.set()

    async def close(self) -> None:
        if self.worker:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
            self.worker = None

    def _save(self, entry: dict) -> None:
        file = self.directory / (entry["deliveryId"] + ".json")
        temp = file.with_suffix(".tmp")
        raw = json.dumps(entry, ensure_ascii=False, separators=(",", ":")).encode()
        if len(raw) > MAX_DELIVERY_BYTES + 8192:
            raise ValueError("Delayed-delivery journal exceeds the size limit.")
        # No credentials are stored here. Atomic replacement makes pending
        # bodies and IDs survive process interruption without partial JSON.
        with os.fdopen(os.open(temp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600), "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, file)

    async def enqueue(self, session_id: str, key_id: str, delivery_id: str, segments: list[dict]) -> str:
        if not SESSION_RE.fullmatch(session_id) or not DELIVERY_RE.fullmatch(delivery_id):
            raise ValueError("Invalid delayed-delivery identity.")
        body = {"protocol": PROTOCOL, "deliveryId": delivery_id, "sessionId": session_id, "segments": segments}
        fingerprint = hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        async with self.lock:
            previous = self.entries.get(delivery_id)
            if previous:
                if previous.get("fingerprint") != fingerprint or previous.get("keyId") != key_id:
                    raise ValueError("A delivery ID cannot refer to a different message.")
                return previous["status"]
            pending = [e for e in self.entries.values() if e["status"] not in ("sent", "failed")]
            if len(pending) >= MAX_PENDING or sum(len(json.dumps(e).encode()) for e in pending) > 128 * 1024 * 1024:
                raise ValueError("Delayed-delivery queue is full; inspect existing receipts.")
            entry = {"deliveryId": delivery_id, "sessionId": session_id, "keyId": key_id, "body": body,
                     "fingerprint": fingerprint, "status": "pending", "createdAt": time.time(), "attempts": 0, "nextAttempt": 0}
            self._save(entry)
            self.entries[delivery_id] = entry
            self._prune()
        self.wake.set()
        return "pending"

    async def reject(self, session_id: str, key_id: str, delivery_id: str, reason: str) -> None:
        """Keep a truthful local failure for output that cannot be submitted."""
        if not SESSION_RE.fullmatch(session_id) or not DELIVERY_RE.fullmatch(delivery_id):
            raise ValueError("Invalid delayed-delivery identity.")
        async with self.lock:
            if delivery_id in self.entries:
                return
            entry = {"deliveryId": delivery_id, "sessionId": session_id, "keyId": key_id,
                     "status": "failed", "createdAt": time.time(), "attempts": 0, "error": reason}
            self._save(entry)
            self.entries[delivery_id] = entry
            self.last_status = "failed"
            self._prune()

    def _prune(self) -> None:
        completed = sorted((e for e in self.entries.values() if e["status"] in ("sent", "failed")), key=lambda e: e["createdAt"])
        for entry in completed[:-256]:
            (self.directory / (entry["deliveryId"] + ".json")).unlink(missing_ok=True)
            self.entries.pop(entry["deliveryId"], None)

    async def _request(self, method: str, url: str, token: str, **kwargs: Any) -> tuple[int, dict]:
        # File uploads wait for the actual LLBot acknowledgement (up to 60s per
        # action). A POST needs more time than a read-only receipt query; after
        # any interruption the durable queue verifies this same delivery ID.
        timeout = 190 if method == "POST" else 15
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout), trust_env=False) as client:
            async with client.request(method, url, headers={"Authorization": "Bearer " + token}, allow_redirects=False, **kwargs) as response:
                data = bytearray()
                async for chunk in response.content.iter_chunked(8192):
                    data.extend(chunk)
                    if len(data) > 65536:
                        raise ValueError("Delayed-delivery receipt exceeds the size limit.")
                try:
                    result = json.loads(data)
                except (ValueError, UnicodeDecodeError):
                    result = {}
                return response.status, result if isinstance(result, dict) else {}

    async def _attempt(self, entry: dict) -> None:
        try:
            home, token, key_id = await asyncio.to_thread(self.connection)
            if key_id != entry["keyId"]:
                entry.update(status="failed", error="Agent owner changed; old message will not be delivered.")
                return
            path = home + "/bridge/v1/astrbot/deliveries"
            if entry["status"] in ("submitting", "verifying"):
                status, result = await self._request("GET", path + "/" + entry["deliveryId"], token, params={"sessionId": entry["sessionId"]})
                if status == 200 and result.get("status") in ("unknown", "not_found"):
                    entry["status"] = "pending"
                    self._save(entry)
                elif status == 200 and result.get("status") in TERMINAL:
                    entry.update(status=result["status"], receipt=result)
                    return
                elif status in (400, 401, 403, 410):
                    entry.update(status="failed", error=f"Delivery authorization or scope rejected (HTTP {status}).")
                    return
                else:
                    entry["status"] = "verifying"
                    return
            if entry["status"] == "pending":
                entry["status"] = "submitting"
                self._save(entry)
                status, result = await self._request("POST", path, token, json=entry["body"])
                if 200 <= status < 300 and result.get("status") in TERMINAL:
                    entry.update(status=result["status"], receipt=result)
                elif status in (400, 401, 403, 410, 413, 415):
                    entry.update(status="failed", error=f"Delivery rejected (HTTP {status}).")
                else:
                    entry["status"] = "verifying"
        except (OSError, ValueError, KeyError, aiohttp.ClientError, asyncio.TimeoutError):
            if entry["status"] == "submitting":
                entry["status"] = "verifying"
            entry["error"] = "Delivery is awaiting a verified Q-PET receipt. No new Agent/tool call was made."
        finally:
            entry["attempts"] += 1
            entry["nextAttempt"] = time.time() + min(60, 2 ** min(entry["attempts"], 6))
            if entry["status"] in TERMINAL:
                entry.pop("body", None)
            self.last_status = entry["status"]
            self._save(entry)

    async def _run(self) -> None:
        while True:
            self.wake.clear()
            for entry in list(self.entries.values()):
                if entry["status"] not in TERMINAL and entry.get("nextAttempt", 0) <= time.time():
                    async with self.lock:
                        await self._attempt(entry)
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=1)
            except asyncio.TimeoutError:
                pass
