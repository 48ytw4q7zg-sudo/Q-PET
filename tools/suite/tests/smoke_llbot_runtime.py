"""Start the locally built LLBot manager and plugins without logging into QQ.

The fixture uses a fresh private directory, disables every OneBot connection,
removes inherited account/launch overrides, and never supplies an Auth Token.
Windows exercises NativeQQ's normal unstarted-account state. Linux uses the
direct protocol's missing-token state because Docker NativeQQ auto-launches QQ.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from runtime_versions import pinned_versions


def load_generator():
    path = Path(__file__).resolve().parents[1] / "configure.py"
    spec = importlib.util.spec_from_file_location("qpet_llbot_smoke_configure", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(module)
    return module


def stop(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                       capture_output=True, timeout=20, check=False)
        process.wait(timeout=15)
    else:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--core", type=Path, required=True)
    args = parser.parse_args()
    node, core = args.node.absolute(), args.core.absolute()
    entry = core / "llbot.js"
    if not node.is_file() or not entry.is_file():
        raise RuntimeError("The actual locally built LLBot/Node entry is missing")
    suite = load_generator()
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="qpet-llbot-runtime-") as temporary:
        root = Path(temporary)
        # The upstream plugin coordinator writes lock/peer state beside its
        # package directories. Exercise the exact built bytes in a temporary
        # copy so even that state cannot touch a user's installed instance.
        isolated_core = root / "built-core"
        shutil.copytree(core, isolated_core)
        entry = isolated_core / "llbot.js"
        plugins = isolated_core / "data/plugins"
        instance = root / "instances/llbot"
        instance.mkdir(parents=True)
        files = suite.Files(root)
        files.put("state/install.json", {"sourceMode": "Vendor", "paths": {"llbotWorkingDirectory": str(instance)}})
        files.commit()
        config = suite.default_config()
        config["ports"]["llbotWeb"] = port
        suite.configure_llbot(files, config, pinned_versions()["llbot"])
        files.commit()
        config_path = instance / "data/instances/qpet-suite/plugins.json"
        configured = json.loads(config_path.read_text("utf-8"))
        for item in configured["entries"]:
            if item["name"] == suite.NTQQ:
                item["config"]["autoLoginUin"] = ""
                item["config"]["mode"] = "native" if os.name == "nt" else "direct"
            elif item["name"] == suite.ONEBOT:
                for connection in item["config"]["connect"]:
                    connection["enable"] = False
        config_path.write_text(json.dumps(configured), "utf-8")
        password = secrets.token_urlsafe(28)
        (instance / "data/webui_token.txt").write_text(password, "utf-8")
        auth_header = hashlib.sha256(password.encode()).hexdigest()
        env = os.environ.copy()
        for name in list(env):
            if name in ("AUTH_TOKEN", "NODE_OPTIONS", "NODE_PATH", "LLBOT_INSTANCE", "WEBUI_TOKEN") or name.startswith(("NTQQ_", "ONEBOT_", "LLBOT_PLUGIN", "LLBOT_MANAGER", "LLBOT_MANAGED")):
                env.pop(name, None)
        env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "DO_NOT_TRACK": "1"})
        command = [str(node), str(entry), "--instance", "qpet-suite", "--plugin-dir", str(plugins),
                   "--plugin", suite.NTQQ, "--plugin", suite.ONEBOT]
        log_path = root / "llbot.log"
        with log_path.open("wb") as log:
            process = subprocess.Popen(command, cwd=instance, env=env, stdin=subprocess.DEVNULL,
                                       stdout=log, stderr=subprocess.STDOUT, start_new_session=os.name != "nt")
            try:
                base = f"http://127.0.0.1:{port}"
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

                def read(path: str, authenticated: bool = True):
                    request = urllib.request.Request(base + path)
                    if authenticated:
                        request.add_header("X-Webui-Token", auth_header)
                    with opener.open(request, timeout=3) as response:
                        return response.read()

                deadline = time.monotonic() + 50
                last_state = None
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError(f"LLBot exited before startup (code {process.returncode})")
                    try:
                        state = json.loads(read("/i/qpet-suite/api/plugins"))
                        selected = {item["name"]: item for item in state.get("data", []) if item["name"] in (suite.NTQQ, suite.ONEBOT)}
                        last_state = {name: {key: item.get(key) for key in ("state", "error", "missingDeps", "hasConfig")} for name, item in selected.items()}
                        if any(item["state"] in ("failed", "missing", "incompatible") or item.get("error") for item in selected.values()):
                            raise RuntimeError("Locally built LLBot plugin failed: " + json.dumps(last_state))
                        offline_services = {"ntMsgApi", "ntFileApi", "ntFriendApi", "ntGroupApi", "ntUserApi",
                                            "ntWebApi", "store", "app", "ntOnebot"}
                        if (len(selected) == 2 and selected[suite.NTQQ]["state"] == "active"
                                and selected[suite.ONEBOT]["state"] == "pending"
                                and all(item.get("hasConfig") and not item.get("disabled") for item in selected.values())
                                and set(selected[suite.ONEBOT].get("missingDeps", [])) <= offline_services):
                            for name, item in selected.items():
                                loaded = Path(item.get("removal", {}).get("path", "")).resolve()
                                if loaded != (plugins / name).resolve():
                                    raise RuntimeError("LLBot loaded a plugin outside the locally built directory")
                            break
                    except (OSError, urllib.error.URLError, json.JSONDecodeError):
                        pass
                    time.sleep(0.2)
                else:
                    raise RuntimeError("LLBot plugin readiness timed out: " + json.dumps(last_state))
                if b"<html" not in read("/", authenticated=False).lower():
                    raise RuntimeError("The locally built LLBot WebUI did not serve HTML")
                try:
                    read("/i/qpet-suite/api/plugins", authenticated=False)
                except urllib.error.HTTPError as error:
                    if error.code not in (401, 403):
                        raise
                else:
                    raise RuntimeError("The LLBot WebUI unexpectedly allowed unauthenticated control access")
                auth = json.loads(read("/i/qpet-suite/api/auth-token/status"))["data"]
                if auth.get("hasToken") or auth.get("online") or auth.get("validation") != "idle":
                    raise RuntimeError("No-login LLBot smoke left the intended missing-credential state")
                print("PASS actual LLBot manager/WebUI, local protocol plugin imports and shared SDK; OneBot waits for login; no QQ account used")
            except Exception:
                log.flush()
                details = log_path.read_text("utf-8", errors="replace").replace(password, "[fixture-password]")
                print("\n".join(details.splitlines()[-50:]))
                raise
            finally:
                stop(process)


if __name__ == "__main__":
    main()
