"""Run installed pi and/or Codex against a disposable, authenticated loopback model. No real QQ or model traffic."""
import argparse
import http.client
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

MODEL = "glm-5.4"
DECISION = "鲸尾测试成功"
PROACTIVE = "你说的鲸尾后来呢"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("assembly", type=Path)
parser.add_argument("--scratch", type=Path, required=True)
parser.add_argument("--agent", choices=("pi", "codex", "both"), default="both")
parser.add_argument("--resident", action="store_true", help="Wait one real idle minute for an unsolicited message")
parser.add_argument("--startup", action="store_true", help="Verify shortcut management inside the disposable profile")
parser.add_argument("--standalone-path", action="store_true", help="Use only Windows, .NET and Node on the server's PATH")
args = parser.parse_args()
dll = args.assembly.resolve(strict=True)
args.scratch.mkdir(parents=True, exist_ok=True)
checks = []


def check(condition, label):
    if not condition:
        raise AssertionError(label)
    checks.append(label)
    print("PASS", label, flush=True)


def read_body(handler):
    if handler.headers.get("Transfer-Encoding", "").lower() != "chunked":
        return handler.rfile.read(int(handler.headers["Content-Length"]))
    parts = []
    while True:
        count = int(handler.rfile.readline().split(b";")[0].strip(), 16)
        if not count:
            handler.rfile.readline()
            return b"".join(parts)
        parts.append(handler.rfile.read(count))
        handler.rfile.readline()


class FixtureProvider(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        if self.path != "/v1/messages" or self.headers.get("x-api-key") != self.server.key:
            self.send_error(403)
            return
        request = json.loads(read_body(self))
        context = json.loads(request["messages"][0]["content"])
        self.server.calls.append((request, context))
        proactive = context["purpose"] == "proactive"
        plan = dict(watch=True, speak=True, lines=[dict(text=PROACTIVE if proactive else DECISION, replyTo=None)],
                    endRound=True, nextCue="下回再说", gesture="inspect")
        payload = json.dumps({"type": "message", "role": "assistant", "model": MODEL, "content": [
            {"type": "text", "text": json.dumps(plan, ensure_ascii=False)}], "stop_reason": "end_turn"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)
        if proactive:
            self.server.unsolicited.set()


def exercise(backend):
    with tempfile.TemporaryDirectory(dir=args.scratch, prefix="agents-") as temp:
        root = Path(temp).resolve()
        profile = root / "profile"
        social = profile / "social"
        social.mkdir(parents=True)
        (root / "sessions").mkdir()
        provider = ThreadingHTTPServer(("127.0.0.1", 0), FixtureProvider)
        provider.key = secrets.token_hex(18)
        provider.calls = []
        provider.unsolicited = threading.Event()
        threading.Thread(target=provider.serve_forever, daemon=True).start()
        config = dict(name="fixture", baseUrl=f"http://127.0.0.1:{provider.server_port}", api="anthropic-messages",
                      credentialRef=dict(source="env", id="Q_PET_MODEL_KEY"), defaultModel=MODEL, models=[dict(id=MODEL)])
        (social / "model-provider.json").write_text(json.dumps(config), encoding="utf-8")
        env = {**os.environ, "Q_PET_DATA_DIR": str(profile), "Q_PET_SESSIONS_DIR": str(root / "sessions"),
               "Q_PET_MODEL_KEY": provider.key}
        dotnet=shutil.which("dotnet")
        if args.standalone_path:
            win=Path(os.environ["SystemRoot"])
            env["PATH"]=os.pathsep.join(map(str,(win,win/"System32",Path(dotnet).parent,Path(shutil.which("node")).parent)))
            check(not shutil.which("codex.exe",path=env["PATH"]) and not shutil.which("codex.cmd",path=env["PATH"]),
                  "login-style PATH contains no Codex CLI")

        def cli(*options):
            return subprocess.run([dotnet, str(dll), *options], cwd=root, env=env, check=True,
                                  capture_output=True, encoding="utf-8", timeout=30).stdout.strip()

        def api(path, data=None, timeout=105):
            connection = http.client.HTTPConnection("127.0.0.1", address.port, timeout=timeout)
            try:
                headers = {"Origin": origin, "X-Q-Pet": "panel", "Content-Type": "application/json"}
                connection.request("GET" if data is None else "POST", path,
                                   None if data is None else json.dumps(data).encode(), headers)
                response = connection.getresponse()
                return response.status, json.loads(response.read())
            finally:
                connection.close()

        try:
            address = urlsplit(cli("--url"))
            origin = f"http://127.0.0.1:{address.port}"
            s = api("/api/social/state")[1]
            check(s["agent"]["available"][backend] and s["model"]["models"] == [MODEL], backend+" executable and isolated model")
            if args.startup:
                link=profile/"startup-shortcuts"/"Q-PET Desktop.lnk"
                check(api("/api/startup",{"enabled":"yes"})[0]==400 and not link.exists(),"invalid startup request has no effect")
                enabled=api("/api/startup",{"enabled":True})[1]
                check(enabled["enabled"] and link.is_file() and api("/api/startup",{"enabled":True})[1]["enabled"],
                      "Windows creates and recognizes its owned shortcut idempotently")
                check(not api("/api/startup",{"enabled":False})[1]["enabled"] and not link.exists(),
                      "turning off login removes only the isolated shortcut")
            code, _ = api("/api/social/settings", dict(agentBackend=backend, modelEnabled=True, modelId=MODEL,
                channel="desktop", proactiveEnabled=False, idleMinutes=1, cooldownMinutes=60, **{"from": "00:00", "until": "00:00"}))
            check(code == 200 and not provider.calls, backend+" selection starts no inference")
            marker = "whale-"+secrets.token_hex(4)
            # A stated preference creates a card; the explicit question derives an intention from that same event.
            _, talk = api("/api/talk", {"text": "我喜欢蓝鲸，我想弄明白鲸尾"+marker})
            state = api("/api/social/state")[1]
            check(talk["conversationLines"][0]["text"] == DECISION and state["agent"]["lastRoute"] == backend,
                  backend+" real subprocess returns a structured reply")
            req, ctx = provider.calls[-1]
            check(len(provider.calls) == 1 and req["model"] == MODEL and marker in ctx["message"]["text"]
                  and not req.get("tools") and req["max_tokens"] == 384, backend+" scoped, tool-free, bounded model request")
            api("/api/talk", {"text": "还记得吗"})
            check(marker in json.dumps(provider.calls[-1][1]["activeCard"], ensure_ascii=False), backend+" receives its scoped active memory")
            check(not list((social/"agent-turns").glob("*")), backend+" ephemeral runtime directory released")
            if args.resident:
                api("/api/social/settings", {"proactiveEnabled": True})
                # The timer must wake the actual selected agent without a browser, a QQ event, or API polling.
                check(provider.unsolicited.wait(110), backend+" independently initiates a turn after a real idle minute")
                deadline = time.monotonic()+15
                bubble = None
                while time.monotonic()<deadline:
                    bubble = api("/api/social/bubble")[1]
                    if bubble:
                        break
                    time.sleep(.2)
                check(bubble and bubble["text"] == PROACTIVE and provider.calls[-1][1]["purpose"] == "proactive" and
                      marker in provider.calls[-1][1]["message"]["text"] and len(provider.calls) == 3,
                      backend+" proactive bubble comes from the real agent and the original intention")
            api("/api/social/settings", {"modelEnabled": False, "proactiveEnabled": False})
            before = len(provider.calls)
            api("/api/talk", {"text": "你好"})
            check(len(provider.calls) == before and api("/api/social/state")[1]["agent"]["lastRoute"] == "offline",
                  backend+" kill switch prevents model calls")
        finally:
            try:
                cli("--stop-panel")
            finally:
                provider.shutdown()
                provider.server_close()


for target in (("pi", "codex") if args.agent == "both" else (args.agent,)):
    exercise(target)
print(json.dumps(dict(passed=len(checks), mockOnly=True, resident=args.resident)))
