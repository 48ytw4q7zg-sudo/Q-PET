"""Check startup API validation and isolated Windows shortcuts, without launching agents or changing real login items."""
import argparse
import http.client
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assembly", type=Path)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--require-installed", action="store_true",
                        help="Fail unless an installed Windows desktop is available for real shortcut checks")
    args = parser.parse_args()
    dll = args.assembly.resolve(strict=True)
    dotnet = shutil.which("dotnet")
    if not dotnet:
        raise RuntimeError("Install the .NET SDK/runtime before running the startup integration checks.")
    args.scratch.mkdir(parents=True, exist_ok=True)
    passed = 0

    def check(condition, label):
        nonlocal passed
        if not condition:
            raise AssertionError(label)
        passed += 1
        print("PASS", label, flush=True)

    with tempfile.TemporaryDirectory(prefix="startup paths with spaces ", dir=args.scratch) as temporary:
        root = Path(temporary).resolve()
        profile = root / "isolated profile"
        profile.mkdir()
        sessions = root / "sessions"
        sessions.mkdir()
        env = dict(os.environ, Q_PET_DATA_DIR=str(profile), Q_PET_SESSIONS_DIR=str(sessions),
                   Q_PET_PI_SESSIONS_DIR=str(root / "pi"), Q_PET_CLAUDE_PROJECTS_DIR=str(root / "claude"),
                   Q_PET_ACTIVITY_DIR=str(root / "activity"))
        folder = profile / "startup-shortcuts"
        link = folder / "Q-PET Desktop.lnk"

        def cli(*options):
            return subprocess.run([dotnet, str(dll), *options], cwd=root, env=env, check=True,
                                  capture_output=True, encoding="utf-8", timeout=30).stdout.strip()

        def api(data=None, *, extra_headers=None):
            headers = {"Origin": origin, "X-Q-Pet": "panel", "Content-Type": "application/json"}
            if extra_headers:
                headers.update(extra_headers)
            connection = http.client.HTTPConnection("127.0.0.1", address.port, timeout=15)
            try:
                connection.request("GET" if data is None else "POST", "/api/startup",
                                   None if data is None else json.dumps(data).encode(), headers)
                response = connection.getresponse()
                body = response.read()
                return response.status, json.loads(body) if body else None
            finally:
                connection.close()

        def shortcut(command):
            # A constant command reads the path from the environment; no shell interpolation of user paths.
            command = "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); " + command
            return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                                  env=dict(env, QPET_STARTUP_TEST_LINK=str(link)), check=True,
                                  capture_output=True, encoding="utf-8", timeout=15).stdout.strip()

        try:
            address = urlsplit(cli("--url"))
            origin = f"http://127.0.0.1:{address.port}"
            code, state = api()
            check(code == 200 and isinstance(state["available"], bool)
                  and state["enabled"] is False and isinstance(state["status"], str),
                  "GET returns the actual disabled startup state before any writes")
            check(api(extra_headers={"Origin": "http://untrusted.invalid"})[0] == 403,
                  "cross-origin startup reads stay blocked")
            check(api({"enabled": True}, extra_headers={"Origin": ""})[0] == 403,
                  "startup writes without the local Origin stay blocked")
            check(api({"enabled": True}, extra_headers={"X-Q-Pet": ""})[0] == 403,
                  "startup writes without the panel header stay blocked")
            for invalid in ({}, {"enabled": "yes"}, {"enabled": 1}, True):
                code, result = api(invalid)
                check(code == 400 and isinstance(result.get("error"), str) and not link.exists(),
                      "invalid startup request creates no shortcut: " + json.dumps(invalid))

            if not state["available"]:
                check(not args.require_installed, "shortcut checks do not require an unavailable Windows installation")
                code, result = api({"enabled": True})
                check(code == 400 and result.get("error") == state["status"] and not link.exists(),
                      "unsupported startup reports its reason without changing the profile")
                print("SKIP Windows COM shortcuts: " + state["status"], flush=True)
            else:
                check(os.name == "nt", "shortcut management is only available on Windows")
                code, enabled = api({"enabled": True})
                check(code == 200 and enabled["enabled"] and link.is_file(),
                      "enabling creates only the isolated shortcut under a path containing spaces")
                check(api()[1] == enabled and api({"enabled": True})[1] == enabled,
                      "GET recognizes the owned shortcut and repeated enable is idempotent")
                details = json.loads(shortcut(
                    "$s=New-Object -ComObject WScript.Shell; $l=$s.CreateShortcut($env:QPET_STARTUP_TEST_LINK); "
                    "@{target=$l.TargetPath;arguments=$l.Arguments;working=$l.WorkingDirectory}|ConvertTo-Json -Compress"))
                check(Path(details["target"]).name.lower() == "electron.exe"
                      and details["arguments"] == '"' + details["working"] + '" --qpet-login'
                      and Path(details["target"]).is_file(),
                      "shortcut quotes the application directory and targets the installed Electron executable")
                code, disabled = api({"enabled": False})
                check(code == 200 and not disabled["enabled"] and not link.exists()
                      and api()[1] == disabled and not api({"enabled": False})[1]["enabled"],
                      "disable removes the isolated shortcut and is idempotent")

                shortcut("$s=New-Object -ComObject WScript.Shell; $l=$s.CreateShortcut($env:QPET_STARTUP_TEST_LINK); "
                         "$l.TargetPath=Join-Path $env:SystemRoot 'System32\\notepad.exe'; "
                         "$l.Arguments='qpet-foreign-fixture'; $l.Save()")
                foreign = link.read_bytes()
                check(not api()[1]["available"], "GET identifies a conflicting shortcut owned by another program")
                check(api({"enabled": True})[0] == 400 and api({"enabled": False})[0] == 400
                      and link.read_bytes() == foreign, "neither enable nor disable changes a foreign shortcut")
                link.unlink()  # Only the fixture created immediately above, inside this temporary profile.
                folder.rmdir()
                folder.write_text("fixture blocks creation of a shortcut directory", encoding="utf-8")
                code, failure = api({"enabled": True})
                check(code == 422 and "开机自启动" in failure.get("error", ""),
                      "startup filesystem failures return a readable JSON error")
                folder.unlink()
        finally:
            cli("--stop-panel")
    print(json.dumps({"passed": passed, "isolatedStartupOnly": True}))


if __name__ == "__main__":
    main()
