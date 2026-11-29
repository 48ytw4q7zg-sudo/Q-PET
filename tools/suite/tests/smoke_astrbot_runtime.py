#!/usr/bin/env python3
"""Exercise an installed, locally built AstrBot wheel against loopback fixtures.

Run after installing the local AstrBot wheel + its dependencies into an isolated
Python environment. No QQ is started; no real provider credentials are used.
    python tools/suite/tests/smoke_astrbot_runtime.py --python /path/to/venv/python
The optional --keep flag retains the private temporary instance for diagnosis.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

REPOSITORY = Path(__file__).resolve().parents[3]
MODEL = "cn/qpet-runtime-fixture"
FINAL = "ASTRBOT_QPET_INTEGRATION_OK"
SESSION = "qpet-runtime-integration"


def free_port() -> int:
    with socket.socket() as connection:
        connection.bind(("127.0.0.1", 0))
        return connection.getsockname()[1]


def run(python: Path, keep: bool = False) -> dict:
    if not python.is_file():
        raise RuntimeError("The supplied Python executable does not exist.")
    inspected = subprocess.run([str(python), "-c", "import importlib.metadata,json,pathlib; d=importlib.metadata.distribution('AstrBot'); u=json.loads(d.read_text('direct_url.json') or '{}'); print(json.dumps({'version':d.version,'localWheel':u.get('url','').startswith('file:') and u.get('url','').endswith('.whl'),'bundledDashboard':pathlib.Path(d.locate_file('astrbot/dashboard/dist/index.html')).is_file()}))"],
                               capture_output=True, timeout=20)
    if inspected.returncode:
        raise RuntimeError("The selected environment does not have AstrBot installed.")
    installation = json.loads(inspected.stdout)
    if installation != {"version": "4.29.4", "localWheel": True, "bundledDashboard": True}:
        raise RuntimeError("This smoke test requires the pinned local AstrBot wheel with its bundled Dashboard.")
    spec = importlib.util.spec_from_file_location("suite_configure_smoke", REPOSITORY / "tools/suite/configure.py")
    configure = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(configure)
    parent = REPOSITORY / ".runtime/astrbot-integration"
    parent.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="runtime-", dir=parent))
    root = directory / "suite"
    instance = root / "instances/astrbot"
    instance.mkdir(parents=True)
    model_key = "fixture_" + secrets.token_hex(24)
    password = "QpetFixtureA7_" + secrets.token_hex(24)
    private: dict = {}
    calls: list[dict] = []
    callbacks: list[dict] = []
    fixture_errors: list[str] = []
    process: subprocess.Popen | None = None
    log_path = directory / "astrbot.log"
    log = None
    server = None
    opener = build_opener(ProxyHandler({}))

    class Fixture(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def send_json(self, body, status=200):
            raw = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == "/v1/models":
                self.send_json({"object": "list", "data": [{"id": MODEL, "object": "model", "owned_by": "fixture"}]})
                return
            if url.path == "/bridge/v1/pet/state":
                if self.headers.get("Authorization") != "Bearer " + private["cooperation"]["bridgeToken"]:
                    fixture_errors.append("Bridge authentication did not match generated private token.")
                    self.send_json({"error": "unauthorized"}, 403)
                    return
                session = parse_qs(url.query).get("sessionId", [""])[0]
                callbacks.append({"session": session})
                if session != SESSION:
                    fixture_errors.append("Real AstrBot tool used a different conversation session.")
                    self.send_json({"error": "scope mismatch"}, 403)
                    return
                self.send_json({"ok": True, "name": "Q-PET", "state": "inspect", "scope": "desktop"})
                return
            self.send_json({"error": "fixture route not found"}, 404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            if self.path != "/v1/chat/completions" or not 0 < length <= 1024 * 1024:
                self.send_json({"error": "fixture request rejected"}, 400)
                return
            request = json.loads(self.rfile.read(length))
            if self.headers.get("Authorization") != "Bearer " + model_key:
                fixture_errors.append("Actual model request did not use the generated model credential.")
            if request.get("model") != MODEL:
                fixture_errors.append("Actual model request changed the full configured model ID.")
            tools = [tool.get("function", {}).get("name") for tool in request.get("tools", [])]
            messages = request.get("messages", [])
            tool_result = any(item.get("role") == "tool" for item in messages)
            calls.append({"model": request.get("model"), "tools": tools, "tool_result": tool_result, "stream": request.get("stream", False),
                          "persona": any("蓝发鲸尾" in str(item.get("content", "")) for item in messages if item.get("role") == "system")})
            use_tool = "qpet_get_state" in tools and not tool_result
            # AstrBot also uses the same provider to generate a conversation
            # title. That legitimate auxiliary request carries no tools.
            tool_calls = [{"id": "call_qpet_smoke", "type": "function", "function": {"name": "qpet_get_state", "arguments": "{}"}}] if use_tool else []
            reason = "tool_calls" if use_tool else "stop"
            message = {"role": "assistant", "content": None if use_tool else FINAL}
            if tool_calls:
                message["tool_calls"] = tool_calls
            if not request.get("stream"):
                self.send_json({"id": "chatcmpl-qpet-smoke", "object": "chat.completion", "created": int(time.time()), "model": MODEL,
                                "choices": [{"index": 0, "message": message, "finish_reason": reason}],
                                "usage": {"prompt_tokens": 24, "completion_tokens": 8, "total_tokens": 32}})
                return
            delta = {"role": "assistant"}
            if tool_calls:
                delta["tool_calls"] = [{"index": 0, **tool_calls[0]}]
            else:
                delta["content"] = FINAL
            common = {"id": "chatcmpl-qpet-smoke", "object": "chat.completion.chunk", "created": int(time.time()), "model": MODEL}
            frames = [
                {**common, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
                {**common, "choices": [{"index": 0, "delta": {}, "finish_reason": reason}]},
                {**common, "choices": [], "usage": {"prompt_tokens": 24, "completion_tokens": 8, "total_tokens": 32}},
            ]
            raw = ("".join("data: " + json.dumps(frame) + "\n\n" for frame in frames) + "data: [DONE]\n\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    try:
        server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        fixture_port = server.server_address[1]
        ports = dict(configure.DEFAULT_PORTS)
        for name in ports:
            ports[name] = free_port()
        ports["qpetBridge"] = fixture_port
        if len(set(ports.values())) != len(ports):
            raise RuntimeError("Ephemeral ports collided; retry the smoke test.")
        env = os.environ.copy()
        env.update({"Q_PET_SUITE_ROOT": str(root), "Q_PET_SUITE_CONFIG": str(root / "config/suite.json"),
                    "ASTRBOT_ROOT": str(instance), "HTTP_HOST": "127.0.0.1",
                    "ASTRBOT_DASHBOARD_INITIAL_PASSWORD": password, "OTEL_SDK_DISABLED": "true",
                    "DO_NOT_TRACK": "1", "NO_PROXY": "127.0.0.1,localhost", "PYTHONUNBUFFERED": "1",
                    "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
        initialized = subprocess.run([str(python), "-m", "astrbot.cli.__main__", "init", "--yes"],
                                     cwd=instance, env=env, capture_output=True, timeout=60)
        if initialized.returncode:
            (directory / "init.log").write_bytes(initialized.stdout + initialized.stderr)
            raise RuntimeError("Actual AstrBot CLI initialization failed; see private init.log.")
        files = configure.Files(root)
        files.put("state/install.json", {"sourceMode": "Vendor"})
        files.put("instances/maibot/config/bot_config.toml", {"bot": {"nickname": "麦麦"}, "personality": {"personality": configure.MAI_DEFAULT_PERSONALITY}})
        files.put("instances/maibot/config/model_config.toml", {"api_providers": [], "models": [], "model_task_config": {}})
        files.commit()
        configure.run(root, "init")
        configure.run(root, "apply", {"ports": ports, "model": {"enabled": True, "id": MODEL, "apiKey": model_key, "baseUrl": f"http://127.0.0.1:{fixture_port}/v1"},
                                       "cooperation": {"enabled": True, "dialogueAgent": "astrbot", "toolAgent": "astrbot"}})
        private = json.loads((root / "config/suite.json").read_text())
        plugin = instance / "data/plugins/astrbot_plugin_qpet"
        shutil.copytree(REPOSITORY / "integrations/astrbot_plugin_qpet", plugin)
        log = log_path.open("wb")
        process = subprocess.Popen([str(python), "-m", "astrbot.cli.__main__", "run"], cwd=instance, env=env,
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                   start_new_session=os.name != "nt")
        base = f"http://127.0.0.1:{ports['astrbotWeb']}"
        auth = {"Authorization": "Bearer " + private["cooperation"]["astrbotApiKey"]}
        deadline = time.monotonic() + 90
        configs = None
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError("AstrBot exited before its API was ready; see private astrbot.log.")
            try:
                with opener.open(Request(base + "/api/v1/chat/configs", headers=auth), timeout=2) as response:
                    if response.status == 200:
                        configs = json.loads(response.read(1024 * 1024))
                        break
            except (URLError, TimeoutError, json.JSONDecodeError):
                time.sleep(0.4)
        if configs is None:
            raise RuntimeError("Actual AstrBot API did not become ready with the automatically provisioned key.")
        try:
            opener.open(Request(base + "/api/v1/chat/configs", headers={"Authorization": "Bearer invalid-smoke-token"}), timeout=5)
            raise RuntimeError("Actual AstrBot accepted an invalid API key.")
        except HTTPError as error:
            if error.code not in (401, 403):
                raise RuntimeError("Unexpected AstrBot authentication failure status.") from None
        payload = {"username": "api_key:" + private["cooperation"]["astrbotKeyId"], "session_id": SESSION, "config_id": "default",
                   "message": "请调用 qpet_get_state 读取当前桌宠状态后报告结果。",
                   "flags": {"enable_streaming": True, "enable_reasoning": False, "enable_inline_genui": False}}
        with opener.open(Request(base + "/api/v1/chat", data=json.dumps(payload).encode(), headers={**auth, "Content-Type": "application/json"}), timeout=60) as response:
            content_type = response.headers.get("Content-Type", "")
            received = response.read(1024 * 1024).decode()
        (directory / "stream.txt").write_text(received)
        if "text/event-stream" not in content_type or FINAL not in received:
            raise RuntimeError("Actual AstrBot Agent did not return the expected final SSE reply; see private stream.txt.")
        if fixture_errors:
            raise RuntimeError("; ".join(sorted(set(fixture_errors))))
        if len(calls) < 2 or not callbacks or not any(call["tool_result"] for call in calls):
            raise RuntimeError("The real Agent did not execute and resume after its Q-PET tool callback.")
        if not any(call["persona"] for call in calls):
            raise RuntimeError("The generated shared Q-PET persona did not reach the real model prompt.")
        return {"ok": True, "runtime": "AstrBot 4.29.4 local wheel", "apiKeyAuth": True, "invalidKeyRejected": True,
                "sharedPersona": True, "fullModelId": MODEL, "modelRequests": len(calls), "scopedToolCallbacks": len(callbacks),
                "sseFinalReply": True, "qqStarted": False, "realProviderCalled": False,
                **({"privateInstance": str(directory)} if keep else {})}
    except Exception:
        keep = True
        print("Runtime smoke failed; private diagnostics retained at " + str(directory), file=sys.stderr)
        raise
    finally:
        if process and process.poll() is None:
            if os.name != "nt":
                os.killpg(process.pid, signal.SIGTERM)
            else:
                process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                if os.name != "nt":
                    os.killpg(process.pid, signal.SIGKILL)
                else:
                    process.kill()
                process.wait(timeout=5)
        if log:
            log.close()
        if server:
            server.shutdown()
            server.server_close()
        if not keep:
            shutil.rmtree(directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", required=True, type=Path)
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    try:
        # Keep the venv launcher path: resolving its symlink would bypass the
        # environment and invoke the bare managed interpreter without packages.
        print(json.dumps(run(args.python.absolute(), args.keep), ensure_ascii=False))
        return 0
    except Exception as error:
        # Never emit child-process output: it may include generated passwords.
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
