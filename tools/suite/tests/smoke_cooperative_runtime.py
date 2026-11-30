#!/usr/bin/env python3
"""Exercise actual Q-PET -> MaiBot -> AstrBot -> MaiBot -> Q-PET desktop delivery.

Only the OpenAI-compatible model is a loopback fixture. All three application
processes, their internal HTTP protocols, SDK gateway, full Agent, trusted tool
context and persisted desktop outbox are real. No QQ client/account is started.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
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
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from smoke_maibot_runtime import diagnostic_excerpt
from runtime_versions import pinned_versions

REPOSITORY = Path(__file__).resolve().parents[3]
MODEL = "cn/qpet-cooperative-fixture"
FINAL = "QPET_COMBINED_RUNTIME_OK"
ASTR_RESULT = "ASTRBOT_ACTUAL_QPET_STATE_OK"
DESKTOP_SCOPE = {"kind": "desktop", "id": "desktop", "botQQ": "qpet"}


def free_port() -> int:
    with socket.socket() as connection:
        connection.bind(("127.0.0.1", 0))
        return connection.getsockname()[1]


def inspect_environment(python: Path, package: str, version: str) -> None:
    versions = pinned_versions()
    script = (
        "import importlib.metadata,json,pathlib; "
        f"d=importlib.metadata.distribution({package!r}); "
        "u=json.loads(d.read_text('direct_url.json') or '{}'); "
        "assert u.get('url','').startswith('file:') and u.get('url','').endswith('.whl'); "
        f"assert d.version=={version!r}; "
    )
    if package == "maibot":
        script += (
            f"assert importlib.metadata.version('maibot-plugin-sdk')=={versions['maiPluginSdk']!r}; "
            "d=importlib.metadata.distribution('maibot-dashboard'); "
            "u=json.loads(d.read_text('direct_url.json') or '{}'); "
            f"assert d.version=={versions['maiDashboard']!r} and u.get('url','').startswith('file:') and u.get('url','').endswith('.whl'); "
        )
    else:
        script += "assert pathlib.Path(d.locate_file('astrbot/dashboard/dist/index.html')).is_file(); "
    checked = subprocess.run([str(python), "-c", script], capture_output=True, timeout=20)
    if checked.returncode:
        raise RuntimeError(f"Requires installed local {package} {version} wheel with its locally built Dashboard.")


def stop_owned(process: subprocess.Popen, graceful: list[str] | None, env: dict, cwd: Path) -> None:
    if process.poll() is not None:
        return
    if graceful:
        try:
            subprocess.run(graceful, cwd=cwd, env=env, capture_output=True, timeout=15, check=False)
            process.wait(timeout=10)
            return
        except (OSError, subprocess.TimeoutExpired):
            pass
    if process.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, timeout=15, check=False)
        else:
            os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        if process.poll() is None:
            if os.name == "nt":
                process.kill()
            else:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)


def run(maibot_python: Path, astrbot_python: Path, qpet_dll: Path, dotnet: str,
        keep: bool = False, prepare_only: bool = False) -> dict:
    versions = pinned_versions()
    inspect_environment(maibot_python, "maibot", versions["maibot"])
    inspect_environment(astrbot_python, "AstrBot", versions["astrbot"])
    if not qpet_dll.is_file() or not qpet_dll.with_suffix(".runtimeconfig.json").is_file():
        raise RuntimeError("Q-PET assembly and runtime configuration are missing.")
    host = shutil.which(dotnet)
    if host is None:
        raise RuntimeError("The selected .NET host was not found.")
    spec = importlib.util.spec_from_file_location("qpet_combined_configure", REPOSITORY / "tools/suite/configure.py")
    configure = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(configure)
    parent = REPOSITORY / ".runtime/cooperative-runtime-smoke"
    parent.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="runtime-", dir=parent))
    root, qpet_home = directory / "suite", directory / "qpet"
    mai_instance = root / "instances/maibot"
    astr_instance = root / "instances/astrbot"
    for path in (mai_instance, astr_instance, qpet_home / "empty-sessions"):
        path.mkdir(parents=True)
    model_key = "fixture_" + secrets.token_hex(24)
    password = "QpetCombinedA7_" + secrets.token_hex(24)
    private, processes, logs = {}, [], []
    calls, errors, observed_states = [], [], []
    latest_status, bubble = {}, None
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
            if urlsplit(self.path).path == "/v1/models":
                self.send_json({"object": "list", "data": [{"id": MODEL, "object": "model"}]})
            else:
                # There is intentionally no mocked Q-PET/AstrBot bridge endpoint.
                self.send_json({"error": "not a model fixture endpoint"}, 404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            if urlsplit(self.path).path != "/v1/chat/completions" or not 0 < length <= 4 * 1024 * 1024:
                self.send_json({"error": "not a model fixture endpoint"}, 400)
                return
            body = json.loads(self.rfile.read(length))
            if self.headers.get("Authorization") != "Bearer " + model_key:
                errors.append("An actual application did not use the generated model API key.")
            if body.get("model") != MODEL:
                errors.append("An actual application changed the complete configured model ID.")
            names = [item.get("function", {}).get("name") for item in body.get("tools", [])]
            messages = body.get("messages", [])
            results = [item for item in messages if item.get("role") == "tool"]
            lookup_result = any(ASTR_RESULT in str(item.get("content", "")) for item in results)
            lookup_loaded = "qpet_lookup" in names
            actual_state = None
            for item in results:
                try:
                    value = json.loads(item.get("content", ""))
                except (TypeError, ValueError):
                    continue
                if not isinstance(value, dict):
                    continue
                if value.get("status") == "loaded" and "qpet_lookup" in value.get("matched_tool_names", []):
                    lookup_loaded = True
                if value.get("name") == "Q-PET" and value.get("scope") == DESKTOP_SCOPE:
                    actual_state = value
            functions = []
            content = FINAL
            if "qpet_get_state" in names:
                engine = "astrbot"
                if actual_state is None:
                    if any(item.get("tool_call_id") == "call_combined_qpet_state" for item in results):
                        errors.append("Actual AstrBot tool did not receive authorized desktop state from Q-PET.")
                    functions = [{"id": "call_combined_qpet_state", "type": "function", "function": {
                        "name": "qpet_get_state", "arguments": "{}"}}]
                else:
                    observed_states.append({"scope": actual_state["scope"], "hasContext": isinstance(actual_state.get("context"), dict)})
                    content = ASTR_RESULT
            elif "tool_search" in names or "reply" in names or lookup_loaded:
                engine = "maibot"
                if lookup_loaded and not lookup_result:
                    functions = [{"id": "call_combined_lookup", "type": "function", "function": {
                        "name": "qpet_lookup", "arguments": json.dumps({"query": "调用 qpet_get_state 读取当前桌面会话状态，再报告检查结果。"}, ensure_ascii=False)}}]
                elif not lookup_result and "tool_search" in names:
                    functions = [{"id": "call_combined_discovery", "type": "function", "function": {
                        "name": "tool_search", "arguments": json.dumps({"query": "qpet_lookup", "limit": 1})}}]
                elif "reply" in names:
                    functions = [{"id": "call_combined_reply", "type": "function", "function": {
                        "name": "reply", "arguments": json.dumps({"chat_anlyze": "当前主人正在验证一体化协作。AstrBot 已通过真实受限工具取得 Q-PET 当前桌面会话状态，并返回成功检查结果。", "reply_style": "简短表达", "after_reply": "wait"}, ensure_ascii=False)}}]
            else:
                engine = "auxiliary"
            calls.append({"engine": engine, "tools": names, "lookupLoaded": lookup_loaded,
                          "actualState": actual_state is not None, "lookupResult": lookup_result,
                          "persona": any("蓝发鲸尾" in str(item.get("content", "")) for item in messages if item.get("role") == "system")})
            reason = "tool_calls" if functions else "stop"
            message = {"role": "assistant", "content": None if functions else content}
            if functions:
                message["tool_calls"] = functions
            if not body.get("stream"):
                self.send_json({"id": "chatcmpl-qpet-combined", "object": "chat.completion", "created": int(time.time()), "model": MODEL,
                                "choices": [{"index": 0, "message": message, "finish_reason": reason}],
                                "usage": {"prompt_tokens": 32, "completion_tokens": 12, "total_tokens": 44}})
                return
            delta = {"role": "assistant"}
            if functions:
                delta["tool_calls"] = [{"index": 0, **functions[0]}]
            else:
                delta["content"] = content
            common = {"id": "chatcmpl-qpet-combined", "object": "chat.completion.chunk", "created": int(time.time()), "model": MODEL}
            frames = [{**common, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
                      {**common, "choices": [{"index": 0, "delta": {}, "finish_reason": reason}]},
                      {**common, "choices": [], "usage": {"prompt_tokens": 32, "completion_tokens": 12, "total_tokens": 44}}]
            raw = ("".join("data: " + json.dumps(frame) + "\n\n" for frame in frames) + "data: [DONE]\n\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    def request_json(url, *, headers=None, body=None, timeout=10):
        payload = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        request_headers = dict(headers or {})
        if payload is not None:
            request_headers["Content-Type"] = "application/json"
        with opener.open(Request(url, data=payload, headers=request_headers), timeout=timeout) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                raise RuntimeError("Unexpected oversized application response.")
            return json.loads(raw)

    def wait_for(check, description, timeout=90):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for name, process, _, _ in processes:
                if process.poll() is not None:
                    raise RuntimeError(f"Actual {name} process exited before {description}.")
            try:
                value = check()
                if value:
                    return value
            except (URLError, TimeoutError, json.JSONDecodeError, OSError):
                pass
            time.sleep(0.25)
        raise RuntimeError("Timed out waiting for " + description + ".")

    def start(name, command, cwd, graceful):
        log = (directory / (name + ".log")).open("wb")
        logs.append(log)
        process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=subprocess.STDOUT, start_new_session=os.name != "nt")
        processes.append((name, process, graceful, cwd))

    try:
        server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        fixture_port = server.server_address[1]
        ports = {name: free_port() for name in configure.DEFAULT_PORTS}
        if fixture_port in ports.values() or len(set(ports.values())) != len(ports):
            raise RuntimeError("Ephemeral ports collided; retry the isolated smoke.")
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("Q_PET_", "ASTRBOT_", "MAIBOT_")) and key not in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "HTTP_PORT"}}
        env.update({"Q_PET_SUITE_ROOT": str(root), "Q_PET_SUITE_CONFIG": str(root / "config/suite.json"),
                    "Q_PET_HOME": str(qpet_home), "Q_PET_SESSIONS_DIR": str(qpet_home / "empty-sessions"),
                    "MAIBOT_INSTANCE_DIR": str(mai_instance), "ASTRBOT_ROOT": str(astr_instance), "HTTP_HOST": "127.0.0.1",
                    "ASTRBOT_DASHBOARD_INITIAL_PASSWORD": password, "DO_NOT_TRACK": "1", "OTEL_SDK_DISABLED": "true",
                    "NO_PROXY": "127.0.0.1,localhost", "PYTHONUNBUFFERED": "1",
                    "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
        commands = [([str(maibot_python), "-m", "src.cli.tool", "init", "--directory", str(mai_instance)], mai_instance),
                    ([str(astrbot_python), "-m", "astrbot.cli.__main__", "init", "--yes"], astr_instance)]
        with (directory / "init.log").open("wb") as initialization_log:
            for command, cwd in commands:
                initialized = subprocess.run(command, cwd=cwd, env=env, capture_output=True, timeout=60)
                initialization_log.write(initialized.stdout + initialized.stderr)
                if initialized.returncode:
                    raise RuntimeError("An actual upstream CLI could not initialize its private instance.")
        files = configure.Files(root)
        files.put("state/install.json", {"sourceMode": "Vendor"})
        files.commit()
        configure.run(root, "init")
        configure.run(root, "apply", {"ports": ports,
                      "model": {"enabled": True, "id": MODEL, "apiKey": model_key, "baseUrl": f"http://127.0.0.1:{fixture_port}/v1"},
                      "cooperation": {"enabled": True, "dialogueAgent": "maibot", "toolAgent": "astrbot"}})
        private = json.loads((root / "config/suite.json").read_text())
        if private["qq"]["enabled"]:
            raise RuntimeError("This smoke must never enable QQ.")
        for source, target in (("maibot-qpet-bridge", mai_instance / "plugins/qpet-cooperation-bridge"),
                               ("astrbot_plugin_qpet", astr_instance / "data/plugins/astrbot_plugin_qpet")):
            shutil.copytree(REPOSITORY / "integrations" / source, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        if prepare_only:
            return {"ok": True, "realLocalProducts": True, "realCliInitialization": True,
                    "sharedConfigurationGenerated": True, "applicationsStarted": False,
                    "fullChainVerified": False, "qqStarted": False,
                    **({"privateInstance": str(directory)} if keep else {})}

        qpet_command = [host, str(qpet_dll)]
        start("qpet", [*qpet_command, "--serve"], qpet_dll.parent, [*qpet_command, "--stop-panel"])
        bridge = f"http://127.0.0.1:{ports['qpetBridge']}/bridge/v1"
        auth = {"Authorization": "Bearer " + private["cooperation"]["bridgeToken"]}
        wait_for(lambda: request_json(bridge + "/status", headers=auth), "the actual Q-PET cooperation listener")
        address = subprocess.run([*qpet_command, "--url"], cwd=qpet_dll.parent, env=env, capture_output=True, timeout=20)
        panel = address.stdout.decode().strip().rstrip("/")
        uri = urlsplit(panel)
        if address.returncode or uri.scheme != "http" or uri.hostname != "127.0.0.1" or not uri.port or uri.path or uri.query or uri.fragment or uri.username:
            raise RuntimeError("Q-PET did not return its actual loopback panel address.")
        start("astrbot", [str(astrbot_python), "-m", "astrbot.cli.__main__", "run"], astr_instance, None)
        astr = f"http://127.0.0.1:{ports['astrbotWeb']}"
        wait_for(lambda: request_json(astr + "/api/v1/chat/configs", headers={"Authorization": "Bearer " + private["cooperation"]["astrbotApiKey"]}),
                 "the actual AstrBot Agent API with generated credentials")
        mai_command = [str(maibot_python), "-m", "src.cli.tool"]
        start("maibot", [*mai_command, "run", "--directory", str(mai_instance)], mai_instance,
              [*mai_command, "host", "shutdown", "--directory", str(mai_instance)])
        wait_for(lambda: request_json(bridge + "/status", headers=auth).get("state", {}).get("maiBridgeReady"),
                 "the actual MaiBot gateway heartbeat")
        # The first heartbeat precedes the Host update_state acknowledgements.
        # Wait until the Mai listener can reject an invalid payload with 400,
        # which proves readiness without injecting a second conversation.
        def gateway_ready():
            try:
                request_json(f"http://127.0.0.1:{ports['maiBridge']}/bridge/v1/events", headers=auth, body={})
            except HTTPError as error:
                return error.code == 400
            return False
        wait_for(gateway_ready, "the actual MaiBot duplex gateway")
        request_json(panel + "/api/talk", headers={"Origin": panel, "X-Q-Pet": "panel"}, timeout=40,
                     body={"text": "请先通过 qpet_lookup 调用 AstrBot 查询当前 Q-PET 桌面状态，然后回复协作检查结果。"})

        def delivered():
            nonlocal latest_status, bubble
            latest_status = request_json(panel + "/api/cooperation")
            bubble = request_json(panel + "/api/social/bubble")
            tasks = latest_status.get("tasks", [])
            return (isinstance(bubble, dict) and FINAL in str(bubble.get("text", ""))
                    and any(item.get("type") == "tool" and item.get("status") == "tool_completed" for item in tasks)
                    and any(item.get("type") == "delivery" and item.get("status") == "sent" for item in tasks))
        wait_for(delivered, "MaiBot continuation and actual Q-PET desktop outbox acknowledgement", timeout=150)
        if errors:
            raise RuntimeError("; ".join(sorted(set(errors))))
        if not observed_states or not all(item["hasContext"] for item in observed_states):
            raise RuntimeError("Real AstrBot did not read Q-PET's authorized desktop state and context.")
        if not any(item["engine"] == "maibot" and item["lookupResult"] for item in calls):
            raise RuntimeError("Real MaiBot did not continue from the real AstrBot result.")
        for engine in ("astrbot", "maibot"):
            if not any(item["engine"] == engine and item["persona"] for item in calls):
                raise RuntimeError("Shared persona was missing from the real " + engine + " prompt.")
        state_directory = qpet_home / "social/cooperation"
        binding = json.loads((state_directory / "cooperation-scopes.json").read_text())
        if len(binding) != 1 or binding[0].get("Scope") != {"Kind": "desktop", "Id": "desktop", "BotQq": "qpet"} or not binding[0].get("MaiStreamId"):
            raise RuntimeError("Actual Host stream did not persist as the sole authorized desktop binding.")
        outbox = json.loads((state_directory / "cooperation-outbox.json").read_text())
        if not outbox or not any(item.get("Result", {}).get("Status") == "sent" for item in outbox):
            raise RuntimeError("Q-PET did not persist its actual desktop send acknowledgement.")
        evidence = {"ok": True, "fullChainVerified": True, "actualQPetIngress": True,
                    "actualMaiBotHostGateway": True, "actualAstrBotFullAgent": True,
                    "actualScopedStateTool": True, "actualMaiBotContinuation": True,
                    "actualQPetDesktopBubble": True, "persistedOutboxReceipts": len(outbox),
                    "modelRequests": len(calls), "fullModelId": MODEL, "sharedPersona": True,
                    "qqStarted": False, "realProviderCalled": False}
        (directory / "fixture-evidence.json").write_text(json.dumps({**evidence, "calls": calls, "tasks": latest_status["tasks"]}, ensure_ascii=False, indent=2))
        return {**evidence, **({"privateInstance": str(directory)} if keep else {})}
    except Exception:
        keep = True
        for log in logs:
            log.flush()
        hidden = {model_key, password}
        def collect_secrets(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    if re.search(r"key|token|password|secret", key, re.I) and isinstance(child, str) and child:
                        hidden.add(child)
                    collect_secrets(child)
            elif isinstance(value, list):
                for child in value:
                    collect_secrets(child)
        collect_secrets(private)
        def task_error(item):
            value = str(item.get("error") or "")
            for secret in hidden:
                if secret:
                    value = value.replace(secret, "<redacted>")
            value = re.sub(r"(?i)bearer\s+\S+", "Bearer <redacted>", value)
            return value.replace(str(directory), "<private-smoke>")[:500]
        print(json.dumps({"smokeDiagnostics": {
            "exceptionFrames": diagnostic_excerpt(directory, {**private, "fixturePassword": password}, model_key,
                                                   ("init.log", "qpet.log", "astrbot.log", "maibot.log")),
            "lastModelRequests": calls[-12:], "observedDesktopStates": len(observed_states),
            "taskStatuses": [{"type": item.get("type"), "status": item.get("status"), "error": task_error(item)} for item in latest_status.get("tasks", [])],
            "fixtureErrors": sorted(set(errors))}}, ensure_ascii=False), file=sys.stderr)
        print("Runtime smoke failed; private diagnostics retained at " + str(directory), file=sys.stderr)
        raise
    finally:
        for _, process, graceful, cwd in reversed(processes):
            stop_owned(process, graceful, env, cwd)
        for log in logs:
            log.close()
        if server:
            server.shutdown()
            server.server_close()
        if not keep:
            shutil.rmtree(directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--maibot-python", type=Path, required=True)
    parser.add_argument("--astrbot-python", type=Path, required=True)
    parser.add_argument("--qpet-dll", type=Path, required=True)
    parser.add_argument("--dotnet", default="dotnet")
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--prepare-only", action="store_true", help="Check real products/CLI init only; does not validate the running chain.")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.maibot_python.absolute(), args.astrbot_python.absolute(), args.qpet_dll.absolute(),
                             args.dotnet, args.keep, args.prepare_only), ensure_ascii=False))
        return 0
    except Exception as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
