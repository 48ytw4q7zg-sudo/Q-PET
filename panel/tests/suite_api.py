"""Exercise the actual suite HTTP endpoints using an isolated, uninstalled profile.

No upstream process, QQ session, provider service or user credential is touched.
"""
import argparse
import base64
import http.client
import json
import os
from pathlib import Path
import subprocess
import tempfile
from urllib.parse import urlsplit

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("assembly", type=Path)
parser.add_argument("--dotnet", default="dotnet")
args = parser.parse_args()
dll = str(args.assembly.resolve(strict=True))

with tempfile.TemporaryDirectory(prefix="qpet-suite-api-") as temporary:
    profile = Path(temporary) / "profile"
    suite = Path(temporary) / "suite"
    config = suite / "config" / "suite.json"
    config.parent.mkdir(parents=True)
    private = {"qq": {"enabled": False, "botQQ": "12345", "ownerQQ": "67890",
                      "qpetGroups": [], "astrbotGroups": [], "maibotGroups": [], "qqPath": ""},
               "model": {"enabled": False, "baseUrl": "http://127.0.0.1:8317/v1", "id": "",
                         "maxTokens": 4096, "apiKey": "fixture-private-model-key"},
               "onebotToken": "fixture-private-onebot-token", "surprise": {"password": "fixture-private-extra"}}
    original = json.dumps(private).encode()
    config.write_bytes(original)
    env = {**os.environ, "Q_PET_HOME": str(profile), "Q_PET_DATA_DIR": str(profile), "Q_PET_SUITE_ROOT": str(suite),
           "Q_PET_SESSIONS_DIR": str(Path(temporary) / "sessions")}

    def cli(command):
        # On Unix the long-lived --serve child inherits --url's standard handles.
        # PIPE + communicate() would wait for that child's EOF even after --url
        # has exited. Files let us wait for the CLI process alone on both OSes.
        with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
            result = subprocess.run([args.dotnet, dll, command], env=env,
                                    stdout=output, stderr=errors, timeout=30)
            output.seek(0)
            errors.seek(0)
            stdout = output.read().decode("utf-8")
            stderr = errors.read().decode("utf-8")
            if result.returncode:
                raise subprocess.CalledProcessError(result.returncode, result.args, stdout, stderr)
            return stdout.strip()

    try:
        origin = cli("--url").rstrip("/")
        address = urlsplit(origin)

        def request(path, body=None, headers=None, method=None):
            connection = http.client.HTTPConnection("127.0.0.1", address.port, timeout=10)
            fields = {"Origin": origin, "Content-Type": "application/json", "X-Q-Pet": "panel"}
            fields.update(headers or {})
            connection.request(method or ("GET" if body is None else "POST"), path,
                               None if body is None else json.dumps(body).encode(), fields)
            response = connection.getresponse()
            data = response.read()
            status = response.status
            connection.close()
            return status, data

        status, body = request("/api/suite")
        value = json.loads(body)
        assert status == 200 and not value["installed"]
        assert b"fixture-private-" not in body and "surprise" not in body.decode()
        assert value["configuration"]["model"]["apiKeyConfigured"] is True
        for endpoint in ("review", "update"):
            code, maintenance = request(f"/api/suite/upstreams/{endpoint}")
            observed = json.loads(maintenance)
            assert code == 200 and not observed["available"] and not observed["running"]
            assert b"fixture-private-" not in maintenance
        assert request("/api/suite", headers={"Host": "outside.invalid"})[0] == 403
        assert request("/api/suite", headers={"Sec-Fetch-Site": "cross-site"})[0] == 403
        for route, data in [
            ("/api/suite/action", {"command": "start", "component": "All"}),
            ("/api/suite/configuration", {"qq": {"enabled": True}}),
            ("/api/suite/open", {"component": "llbot"}),
            ("/api/suite/upstreams/review/run", {}),
            ("/api/suite/upstreams/review/settings", {"enabled": True}),
            ("/api/suite/upstreams/review/ack", {"reportId": "fixture-report"}),
            ("/api/suite/upstreams/review/notice", {"reportId": "a" * 32}),
            ("/api/suite/upstreams/update", {}),
            ("/api/suite/upstreams/update/preview", {}),
            ("/api/suite/upstreams/update/preview", {"mode": "advanced"}),
            ("/api/suite/upstreams/update/preview", {"mode": "whole"}),
            ("/api/suite/upstreams/update/preview", {"mode": "whole-release"}),
            ("/api/suite/upstreams/update", {"planId": "a" * 32, "planHash": "b" * 64, "confirmAdvanced": False}),
            ("/api/suite/upstreams/rollback", {}),
            ("/api/suite/upstreams/recover", {}),
        ]:
            assert request(route, data, {"Origin": "https://outside.invalid"})[0] == 403
            assert request(route, data, {"X-Q-Pet": ""})[0] == 403
            assert request(route, data)[0] == 400  # This fixture has no installed controller.
        for data in [{"command": "start", "component": 3}, {"command": "start", "component": "../llbot"},
                     {"command": "start; whoami", "component": "All"}, []]:
            assert request("/api/suite/action", data)[0] == 400
        for endpoint in ("review/run", "update", "update/preview", "rollback", "recover"):
            for body in ([], {"repository": "https://outside.invalid/source"}, {"script": "../other.ps1"}, {"force": True}):
                assert request(f"/api/suite/upstreams/{endpoint}", body)[0] == 400
        for body in ({"mode": "nightly"}, {"mode": True}, {"mode": "stable", "force": True}):
            assert request("/api/suite/upstreams/update/preview", body)[0] == 400
        assert request("/api/suite/upstreams/whole-suite", {})[0] in (404, 405), "No empty-object whole-update route may bypass preview confirmation"
        for body in ({"planId": "a" * 32, "planHash": "b" * 64},
                     {"planId": "a" * 32, "planHash": "b" * 64, "confirmAdvanced": "true"},
                     {"planId": "a" * 32, "planHash": "b" * 64, "confirmAdvanced": True, "script": "other.ps1"}):
            assert request("/api/suite/upstreams/update", body)[0] == 400
        for body in ({"enabled": "true"}, {"enabled": True, "interval": 0}, {}):
            assert request("/api/suite/upstreams/review/settings", body)[0] == 400
        notice = "/api/suite/upstreams/review/notice"
        for body in ([], {}, {"reportId": None}, {"reportId": 123}, {"reportId": ""},
                     {"reportId": "a" * 31}, {"reportId": "a" * 33}, {"reportId": "A" * 32},
                     {"reportId": "g" * 32}, {"reportId": "a" * 31 + "\n"},
                     {"reportId": "a" * 32, "read": True}):
            code, body = request(notice, body)
            assert code == 400 and json.loads(body)["error"] == "请指定当前报告，再领取桌宠提醒。"
        for headers in ({"Host": "outside.invalid"}, {"Sec-Fetch-Site": "cross-site"},
                        {"Sec-Fetch-Site": "same-site"}, {"Origin": ""}, {"Content-Type": "text/plain"}):
            assert request(notice, {"reportId": "a" * 32}, headers)[0] == 403
        assert request(notice, {"reportId": "a" * 32, "oversize": "x" * 20000})[0] == 413
        for method in ("GET", "HEAD"):
            connection = http.client.HTTPConnection("127.0.0.1", address.port, timeout=10)
            connection.request(method, notice, headers={"Origin": origin})
            response = connection.getresponse()
            code, allowed, body = response.status, response.getheader("Allow"), response.read()
            connection.close()
            assert code == 405, f"{method} cannot claim or acknowledge a desktop notification: {code}"
            assert allowed == "POST" and not body, f"{method} must advertise only POST without serving an asset"
        assert config.read_bytes() == original
        assert not (suite / "state").exists()
        assert request("/suite.mjs")[0] == 200 and request("/suite.css")[0] == 200
        assert request("/media-view.mjs")[0] == 200, "shared media module must be in the production asset allowlist"
        assert request("/maintenance-notice.mjs")[0] == 200, "weekly notification module must be served to the real desktop"
        # A real HTTP body >16 KiB must reach the conversation validator; only
        # this same-origin route has the 8 MiB attachment ceiling.
        media_input = {"text": "attachment fixture", "attachments": [{"type": "image", "data": {
            "file": "base64://" + base64.b64encode(b"x" * 20000).decode()}}]}
        code, body = request("/api/talk", media_input)
        assert code == 400 and "附件对话需要" in json.loads(body)["error"], (code, body[:100])
        assert request("/api/talk", media_input, {"Origin": "https://outside.invalid"})[0] == 403
        assert request("/api/suite/configuration", {"oversize": "x" * 20000})[0] == 413
        # Media downloads use only content-addressed ids and serve unknown active
        # formats as downloads, while preserving the panel's cross-origin guard.
        store = profile / "social" / "cooperation-media"
        store.mkdir(exist_ok=True)
        media_id = "a" * 64
        (store / media_id).write_bytes(b"<script>fixture</script>")
        (store / (media_id + ".json")).write_text(json.dumps({"Id": media_id, "Type": "file", "Name": "fixture.html",
            "ContentType": "application/octet-stream", "Size": 24}), encoding="utf-8")
        assert request("/api/cooperation/media/" + media_id)[0] == 200
        assert request("/api/cooperation/media/" + media_id, headers={"Origin": "https://outside.invalid"})[0] == 403
        assert request("/api/cooperation/media/missing")[0] == 404
        print("PASS suite HTTP state redaction, CSRF/host guards, action validation, asset serving and no uninstalled mutations")

        standalone = json.loads(request("/api/social/state")[1])
        assert not standalone["configurationOwner"]["managedBySuite"]
        assert request("/api/social/settings", {"modelOutputTokens": 2048, "ownerQq": "77777"})[0] == 200
        assert request("/api/providers/clear", {})[0] == 200
        assert request("/api/social/settings", standalone["settings"])[0] == 200

        # A local installation record activates a single configuration owner.
        # No controller or upstream process is launched by this fixture.
        (suite / "state").mkdir()
        (suite / "state" / "install.json").write_text('{"schemaVersion":1,"sourceMode":"Vendor"}', encoding="utf-8")
        status, body = request("/api/social/state")
        current = json.loads(body)
        assert status == 200 and current["configurationOwner"]["managedBySuite"]
        assert b"fixture-private-" not in body
        assert json.loads(request("/api/providers")[1])["managedBySuite"]
        settings = current["settings"]
        for patch in [
            {"modelEnabled": True}, {"modelId": "a-different-model"}, {"agentBackend": "codex"},
            {"modelOutputTokens": 2048}, {"qqEnabled": True}, {"gateway": "ws://127.0.0.1:9999/"},
            {"ownerQq": "77777"}, {"groups": ["88888"]},
            {"proactiveEnabled": True, "modelEnabled": True},
        ]:
            code, body = request("/api/social/settings", patch)
            assert code == 400 and "统一组件" in json.loads(body)["error"], patch
        for route, patch in [
            ("/api/providers/import", {}), ("/api/providers/select", {"key": "pi:unowned"}),
            ("/api/providers/clear", {}), ("/api/social/qq/token", {"clear": True}),
            ("/api/social/qq/token", {"token": "another-private-token"}),
            ("/api/providers/test", {"model": "a-different-model"}),
        ]:
            code, body = request(route, patch)
            assert code == 400 and "统一组件" in json.loads(body)["error"], route
        # Old clients may send the unchanged settings snapshot; mutable activity
        # preferences still work and protected values keep their authoritative owner.
        assert request("/api/social/settings", settings)[0] == 200
        code, body = request("/api/social/settings", {"proactiveEnabled": True, "idleMinutes": 3,
                                                    "qqGroupMode": "lively", "cooldownMinutes": 12})
        updated = json.loads(body)
        assert code == 200 and updated["settings"]["idleMinutes"] == 3
        assert updated["settings"]["proactiveEnabled"] and updated["settings"]["qqGroupMode"] == "lively"
        assert not updated["settings"]["modelEnabled"]
        assert request("/api/social/qq/reconnect", {})[0] == 200
        assert config.read_bytes() == original
        print("PASS managed configuration rejects contrary legacy writes, token/provider bypasses and preserves activity controls")
    finally:
        cli("--stop-panel")

    # Actual shipping CLI entry points must lock the program's home even when
    # a legacy override sends panel data elsewhere. Do not let model/core
    # writers or the Electron helper bypass a pending whole-suite transaction.
    outside_data = Path(temporary) / "outside-data"
    guard = profile / "program-update.json"
    guard.write_text(json.dumps({"schemaVersion": 1, "jobId": "a" * 32, "token": "b" * 64, "assembly": ""}))
    blocked_env = {**env, "Q_PET_DATA_DIR": str(outside_data)}
    for command in (["--url"], ["--serve"], ["--program-lease"], ["--model-smoke"],
                    ["--use-core", "fixture-missing-core"], ["--use-model", "fixture-missing-model"]):
        blocked = subprocess.run([args.dotnet, dll, *command], env=blocked_env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
        assert blocked.returncode != 0 and "等待恢复" in blocked.stderr.decode("utf-8"), command
        assert not outside_data.exists(), "A rejected old data override must not create or alter personal data"
    print("PASS actual program/home leases, crash guard, data override isolation and model/core CLI writers")
