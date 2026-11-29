"""Exercise the actual suite HTTP endpoints using an isolated, uninstalled profile.

No upstream process, QQ session, provider service or user credential is touched.
"""
import argparse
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
    env = {**os.environ, "Q_PET_DATA_DIR": str(profile), "Q_PET_SUITE_ROOT": str(suite),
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

        def request(path, body=None, headers=None):
            connection = http.client.HTTPConnection("127.0.0.1", address.port, timeout=10)
            fields = {"Origin": origin, "Content-Type": "application/json", "X-Q-Pet": "panel"}
            fields.update(headers or {})
            connection.request("GET" if body is None else "POST", path,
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
        assert request("/api/suite", headers={"Host": "outside.invalid"})[0] == 403
        assert request("/api/suite", headers={"Sec-Fetch-Site": "cross-site"})[0] == 403
        for route, data in [
            ("/api/suite/action", {"command": "start", "component": "All"}),
            ("/api/suite/configuration", {"qq": {"enabled": True}}),
            ("/api/suite/open", {"component": "llbot"}),
        ]:
            assert request(route, data, {"Origin": "https://outside.invalid"})[0] == 403
            assert request(route, data, {"X-Q-Pet": ""})[0] == 403
            assert request(route, data)[0] == 400  # This fixture has no installed controller.
        for data in [{"command": "start", "component": 3}, {"command": "start", "component": "../llbot"},
                     {"command": "start; whoami", "component": "All"}, []]:
            assert request("/api/suite/action", data)[0] == 400
        assert config.read_bytes() == original
        assert not (suite / "state").exists()
        assert request("/suite.mjs")[0] == 200 and request("/suite.css")[0] == 200
        print("PASS suite HTTP state redaction, CSRF/host guards, action validation, asset serving and no uninstalled mutations")
    finally:
        cli("--stop-panel")
