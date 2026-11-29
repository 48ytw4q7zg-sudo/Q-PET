"""Exercise QQ connection diagnostics with disposable local mocks, without contacting QQ.

Requires a published QPet.Panel.dll, .NET 10 and websockets >= 14. All listener
ports and profile paths are temporary. Credentials are synthetic and never printed.

    python panel/tests/qq_connection.py panel/bin/verify/QPet.Panel.dll --scratch panel/bin/test-data

Add --keepalive to verify the real 20-second PING / 10-second PONG timeout.
"""

import argparse
import base64
import hashlib
import http.client
import json
import logging
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from websockets.sync.server import serve


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("assembly", type=Path)
parser.add_argument("--scratch", type=Path, required=True)
parser.add_argument("--keepalive", action="store_true")
args = parser.parse_args()
dll = args.assembly.resolve(strict=True)
dotnet = shutil.which("dotnet")
if not dotnet:
    parser.error(".NET 10 SDK/runtime is required")
args.scratch.mkdir(parents=True, exist_ok=True)
checks = []


def check(condition, label):
    if not condition:
        raise AssertionError(label)
    checks.append(label)
    print("PASS", label, flush=True)


def wait_for(predicate, label, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.08)
    raise AssertionError("timed out: " + label)


def lifecycle():
    return {"post_type": "meta_event", "meta_event_type": "lifecycle", "sub_type": "connect",
            "self_id": 90001, "time": int(time.time())}


def heartbeat(online=True):
    return {"post_type": "meta_event", "meta_event_type": "heartbeat", "self_id": 90001,
            "status": {"online": online, "good": online}, "interval": 30000, "time": int(time.time())}


class SilentPongGateway(BaseHTTPRequestHandler):
    """Complete WS upgrade and send lifecycle, but deliberately never answer PING."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer " + self.server.key:
            self.send_error(401)
            return
        value = self.headers.get("Sec-WebSocket-Key", "")
        accepted = base64.b64encode(hashlib.sha1(
            (value + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accepted)
        self.end_headers()
        payload = json.dumps(lifecycle()).encode()
        header = bytes([0x81, len(payload)]) if len(payload) < 126 else bytes([0x81, 126]) + len(payload).to_bytes(2, "big")
        frame = header + payload
        self.wfile.write(frame)
        self.wfile.flush()
        self.connection.settimeout(40)
        try:
            while self.connection.recv(4096):
                pass
        except (TimeoutError, ConnectionError, OSError):
            pass
        self.close_connection = True


token = secrets.token_hex(24)
private_body = "fixture-private-error-" + secrets.token_hex(12)
lock = threading.Lock()
requests = []
peers = {}
actions = []
logger = logging.getLogger("qpet.qq-connection-fixture")
logger.addHandler(logging.NullHandler())
logger.propagate = False


def process_request(connection, request):
    authorized = request.headers.get("Authorization") == "Bearer " + token
    with lock:
        requests.append((request.path, authorized))
    if request.path.startswith("/http/"):
        return connection.respond(HTTPStatus(int(request.path.rsplit("/", 1)[1])), private_body)
    if not authorized:
        return connection.respond(HTTPStatus.UNAUTHORIZED, private_body)
    if request.path == "/slow":
        time.sleep(6.5)  # Deliberately longer than Q-PET's five-second handshake limit.
    return None


def onebot(ws):
    path = ws.request.path
    with lock:
        peers[path] = ws
    try:
        if path == "/malformed":
            ws.send("not-json")
        elif path == "/foreign":
            ws.send(json.dumps({"hello": "another websocket service"}))
        elif path == "/binary":
            ws.send(b"not a OneBot text event")
        elif path == "/close":
            ws.close(1000, private_body)
            return
        elif path == "/oversized":
            ws.send("x" * (65536 + 1))
        elif path != "/silent":
            ws.send(json.dumps(lifecycle()))
        for message in ws:
            with lock:
                actions.append(json.loads(message).get("action"))
    except Exception:
        pass


gateway = serve(onebot, "127.0.0.1", 0, process_request=process_request, logger=logger, close_timeout=1)
threading.Thread(target=gateway.serve_forever, daemon=True).start()
port = gateway.socket.getsockname()[1]


def exercise(key, invalid=False):
    with tempfile.TemporaryDirectory(dir=args.scratch, prefix="qq-connection-") as temporary:
        root = Path(temporary)
        profile = root / "profile"
        sessions = root / "sessions"
        sessions.mkdir()
        env = {**os.environ, "Q_PET_DATA_DIR": str(profile), "Q_PET_SESSIONS_DIR": str(sessions),
               "Q_PET_ONEBOT_TOKEN": key}

        def cli(*options):
            return subprocess.run([dotnet, str(dll), *options], env=env, cwd=root,
                                  capture_output=True, text=True, encoding="utf-8", check=True, timeout=25).stdout.strip()

        address = urlsplit(cli("--url"))
        origin = f"http://127.0.0.1:{address.port}"

        def api(path, body=None, *, expected=200, omit_headers=()):
            connection = http.client.HTTPConnection("127.0.0.1", address.port, timeout=10)
            try:
                headers = {"Origin": origin, "X-Q-Pet": "panel", "Content-Type": "application/json"}
                for name in omit_headers:
                    headers.pop(name, None)
                connection.request("GET" if body is None else "POST", path,
                                   None if body is None else json.dumps(body).encode(), headers)
                response = connection.getresponse()
                data = response.read()
                if response.status != expected:
                    raise AssertionError("fixture panel API returned HTTP " + str(response.status))
                return json.loads(data) if data else None
            finally:
                connection.close()

        def state():
            value = api("/api/social/state")
            serialized = json.dumps(value)
            if token in serialized or private_body in serialized:
                raise AssertionError("connection diagnostics leaked a fixture credential or response body")
            return value

        def configure(path, other_port=None):
            return api("/api/social/settings", {"qqEnabled": True,
                       "gateway": f"ws://127.0.0.1:{other_port or port}{path}", "ownerQq": "22201", "groups": [],
                       "modelEnabled": False, "proactiveEnabled": False})

        def expect(text, label, timeout=10):
            wait_for(lambda: text in state()["gatewayStatus"], label, timeout)
            check(True, label)

        try:
            if invalid:
                with lock:
                    before = len(requests)
                configure("/invalid-token")
                wait_for(lambda: any(s in state()["gatewayStatus"] for s in ("Token 格式无效", "无法读取 OneBot Token")),
                         "invalid token diagnosis")
                with lock:
                    unchanged = len(requests) == before
                check(unchanged, "invalid token produces a safe diagnosis before opening a gateway connection")
                api("/api/social/settings", {"qqEnabled": False})
                expect("已关闭", "the background runner survives an invalid token")
                return

            token_state = api("/api/social/qq/token")
            check(set(token_state) == {"available", "configured", "source", "status"}
                  and isinstance(token_state["available"], bool) and token_state["configured"] is True
                  and token_state["source"] == "environment" and isinstance(token_state["status"], str)
                  and token not in json.dumps(token_state),
                  "token status exposes exactly four safe fields and identifies the environment fallback")
            invalid_token = "fixture-invalid " + token
            rejection = api("/api/social/qq/token", {"token": invalid_token}, expected=400)
            check(isinstance(rejection, dict) and isinstance(rejection.get("error"), str)
                  and token not in json.dumps(rejection) and invalid_token not in json.dumps(rejection)
                  and api("/api/social/qq/token") == token_state,
                  "invalid token input returns 400 without echoing the value or changing the environment fallback")

            for status in (401, 403, 404, 200, 503):
                configure("/http/" + str(status))
                expect("HTTP " + str(status), f"HTTP {status} handshake failures are distinguished without response text")

            with socket.socket() as refused:
                refused.bind(("127.0.0.1", 0))
                configure("/", refused.getsockname()[1])
                expect("端口拒绝连接", "a bound non-listening port reports connection refused")

            configure("/slow")
            expect("超时", "a stalled handshake reports timeout", 12)
            for path in ("/api", "/event"):
                configure(path)
                expect("需要同时收发", "a one-way " + path + " endpoint gets a combined-endpoint explanation")
                with lock:
                    contacted = any(p == path for p, _ in requests)
                check(not contacted, "one-way endpoint configuration opens no gateway connection")

            configure("/silent")
            expect("等待 OneBot v11 事件确认", "an HTTP upgrade alone is not reported as a verified OneBot connection")
            configure("/malformed")
            expect("无效 JSON", "non-JSON websocket data gets a protocol diagnosis")
            configure("/foreign")
            expect("不符合 OneBot v11", "a different websocket service does not appear connected to OneBot")
            with lock:
                peers["/foreign"].send(json.dumps(lifecycle()))
            expect("OneBot v11 已连接", "a later valid lifecycle event confirms the same connection")

            configure("/binary")
            expect("非文本数据", "binary data is not mistaken for a OneBot event")
            configure("/close")
            expect("代码 1000", "normal peer closure is reported without the peer's private description")
            configure("/oversized")
            expect("64 KiB", "oversized events fail with a bounded, specific diagnosis")

            configure("/healthy")
            expect("OneBot v11 已连接", "an authenticated OneBot lifecycle confirms the connection")
            with lock:
                peers["/healthy"].send(json.dumps(heartbeat(False)))
            expect("QQ 账号离线", "gateway connectivity and QQ account login are distinguished")
            with lock:
                peers["/healthy"].send(json.dumps(heartbeat(True)))
            expect("OneBot v11 已连接", "a healthy heartbeat restores the account state")

            with lock:
                before_reconnect = len(requests)
            api("/api/social/qq/reconnect", {}, expected=403, omit_headers=("X-Q-Pet",))
            api("/api/social/qq/reconnect", {}, expected=403, omit_headers=("Origin",))
            with lock:
                protected = len(requests) == before_reconnect and not actions
            check(protected, "reconnect rejects missing panel headers or Origin without reconnecting or sending actions")
            reconnect = api("/api/social/qq/reconnect", {})
            check(set(reconnect) == {"enabled", "status"} and reconnect["enabled"] is True
                  and isinstance(reconnect["status"], str) and token not in json.dumps(reconnect),
                  "authorized reconnect returns only enabled and a safe status")

            def reconnected():
                with lock:
                    return len(requests) > before_reconnect

            wait_for(reconnected, "authorized reconnect reaches the mock gateway again")
            expect("OneBot v11 已连接", "authorized reconnect establishes another verified OneBot connection")
            with lock:
                no_reconnect_actions = not actions
            check(no_reconnect_actions, "reconnecting does not invoke OneBot actions or send QQ messages")

            if args.keepalive:
                silent = ThreadingHTTPServer(("127.0.0.1", 0), SilentPongGateway)
                silent.key = token
                threading.Thread(target=silent.serve_forever, daemon=True).start()
                try:
                    configure("/", silent.server_port)
                    expect("OneBot v11 已连接", "the no-PONG fixture initially connects")
                    expect("等待重连", "real PING/PONG timeout detects an unresponsive gateway", 38)
                finally:
                    api("/api/social/settings", {"qqEnabled": False})
                    silent.shutdown()
                    silent.server_close()

            api("/api/social/settings", {"qqEnabled": False})
            expect("已关闭", "disabling QQ terminates the connection and retry loop")
            with lock:
                authorized = all(ok for path, ok in requests if path not in ("/invalid-token",))
                no_actions = not actions
            check(authorized, "every mock handshake uses the synthetic environment token through the Authorization header")
            check(no_actions, "connection diagnosis sends no QQ messages and invokes no OneBot actions")
            for path in profile.rglob("*.json"):
                check(token.encode() not in path.read_bytes(), "a profile JSON file does not persist the environment token")
        finally:
            cli("--stop-panel")


try:
    exercise(token)
    exercise("fixture-invalid\nheader", invalid=True)
finally:
    gateway.shutdown()

print(json.dumps({"passed": len(checks), "mockOnly": True, "keepalive": args.keepalive}))
