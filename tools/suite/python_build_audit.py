"""Portable native Python packaging audit; frontends use explicit CI fixtures.

This does not replace the complete Windows source suite. Its repeat-build
comparison covers three Python wheels for one OS, fixed dependency inputs,
and a small fixture frontend. Real dashboard bundles/QQ accounts are excluded.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time

import python_dependencies as dependencies
import source_build

REPOSITORY = Path(__file__).resolve().parents[2]
FIXTURE = b"<!doctype html><html><head><title>Q-PET Python packaging CI fixture</title></head><body>Not the production dashboard.</body></html>\n"
SCOPE = ("Python wheel packaging and locked backend/runtime installation on the observed OS. "
         "AstrBot and MaiBot Dashboard contain an explicit static CI fixture, not real frontend builds. "
         "Application runtime smoke is not run; only package metadata and dependency compatibility are checked. "
         "No full-product byte reproducibility, actual QQ account, or user-computer acceptance claim.")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def resolve_uv(path: Path) -> Path:
    selected = shutil.which(str(path)) if not path.is_absolute() else None
    result = Path(selected or path).absolute()
    if not result.is_file():
        raise ValueError("uv executable was not found; provide its path or put the pinned uv on PATH")
    return result


def environment() -> dict:
    result = {name: value for name, value in os.environ.items()
              if not name.startswith(("UV_", "PIP_", "PYTHON"))}
    result.update({"PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
                   "SOURCE_DATE_EPOCH": "946684800", "ASTRBOT_BUILD_DASHBOARD": "0"})
    return result


def classify_step(exit_code: int | None, output: str, *, expected_failure: bool = False,
                  failure_contains: str | None = None,
                  forbidden_artifacts: Path | None = None) -> tuple[bool, str]:
    """Validate a negative step's meaning before it can enter evidence as passed."""
    if exit_code is None:
        return False, "Native command did not complete before its timeout"
    if not expected_failure:
        return exit_code == 0, "Native exit code was zero" if exit_code == 0 else "Native command returned nonzero"
    if exit_code == 0:
        return False, "Expected native rejection, but the command succeeded"
    if not failure_contains:
        return False, "Negative test has no required semantic rejection criterion"
    if failure_contains not in output:
        return False, f"Nonzero exit did not contain the required rejection: {failure_contains}"
    if forbidden_artifacts is not None and list(forbidden_artifacts.glob("*.whl")):
        return False, "Negative build produced a wheel despite the expected hash rejection"
    return True, (f"Native command rejected with {failure_contains}" +
                  (" and produced no wheel" if forbidden_artifacts is not None else ""))


class Audit:
    def __init__(self, uv: Path, output: Path, install: bool):
        self.uv = resolve_uv(uv)
        self.output = output.absolute()
        self.install = install
        self.platform = "windows" if os.name == "nt" else "linux"
        if self.platform == "linux" and sys.platform != "linux":
            raise ValueError("Python audit currently supports Windows and Linux x64")
        if platform.machine().lower() not in {"amd64", "x86_64"}:
            raise ValueError("Reviewed Python runtime locks target x86_64 only")
        base = REPOSITORY / ".runtime" / "python-audit" / self.platform
        base.mkdir(parents=True, exist_ok=True)
        self.work = Path(tempfile.mkdtemp(prefix="run-", dir=base))
        self.env = environment()
        self.proof = dependencies.plan(REPOSITORY)
        self.component_lock = json.loads((REPOSITORY / "deploy/components.lock.json").read_text("utf-8-sig"))
        self.evidence = {"schemaVersion": 1, "scope": SCOPE, "platform": self.platform,
                         "startedAt": datetime.now(timezone.utc).isoformat(), "result": "running",
                         "pythonDependencyProof": self.proof, "fixtureSha256": hashlib.sha256(FIXTURE).hexdigest(),
                         "sourceDateEpoch": 946684800, "steps": [], "builds": [], "interpreterVersions": {},
                         "installRequested": install, "workDirectory": str(self.work),
                         "applicationRuntimeSmoke": "not-run",
                         "dependencyFingerprint": self.proof["fingerprint"],
                         "harnessSha256": sha256(Path(__file__))}

    def run(self, name: str, command: list[str], *, cwd: Path | None = None,
            expected_failure: bool = False, failure_contains: str | None = None,
            forbidden_artifacts: Path | None = None, timeout: int = 900) -> str:
        log = self.work / "logs" / f"{len(self.evidence['steps']) + 1:02d}-{name}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        timeout_error = None
        with log.open("wb") as stream:
            try:
                process = subprocess.run(command, cwd=cwd or self.work, env=self.env, stdout=stream,
                                         stderr=subprocess.STDOUT, timeout=timeout, check=False)
            except subprocess.TimeoutExpired as error:
                timeout_error = error
        text = log.read_text("utf-8", errors="replace")
        exit_code = None if timeout_error else process.returncode
        accepted, reason = classify_step(exit_code, text, expected_failure=expected_failure,
                                         failure_contains=failure_contains, forbidden_artifacts=forbidden_artifacts)
        self.evidence["steps"].append({"id": name, "name": name, "command": command, "exitCode": exit_code,
                                       "expected": "nonzero" if expected_failure else "zero",
                                       "result": "passed" if accepted else "failed",
                                       "reason": reason,
                                       "requiredFailureText": failure_contains,
                                       "timedOut": bool(timeout_error),
                                       "seconds": round(time.monotonic() - started, 3),
                                       "log": str(log.relative_to(REPOSITORY)), "logSha256": sha256(log)})
        self.save()
        print(f"{name}: exit {exit_code} ({'expected' if accepted else 'unexpected'})", flush=True)
        if timeout_error:
            raise RuntimeError(f"Native step {name} timed out after {timeout}s; see {log.relative_to(REPOSITORY)}") from timeout_error
        if not accepted:
            raise RuntimeError(f"Native step {name} failed: {reason}; see {log.relative_to(REPOSITORY)}")
        return text

    def uv_command(self, *args: object) -> list[str]:
        return [str(self.uv), "--no-config", "--no-cache", *(str(arg) for arg in args)]

    def save(self):
        self.evidence["generatedAt"] = datetime.now(timezone.utc).isoformat()
        self.evidence["sourceCommit"] = self.evidence.get("gitCommit")
        self.evidence["sourceDirty"] = self.evidence.get("gitDirty")
        self.evidence["sourceBuildId"] = self.evidence.get("sourcePlan", {}).get("buildId")
        self.evidence["pythonVersions"] = {name: item["version"] for name, item in self.evidence["interpreterVersions"].items()}
        self.evidence["artifacts"] = [{"component": component, "round": build["repeat"], **artifact,
                                       "scope": "Python packaging with explicit static CI frontend fixture"}
                                      for build in self.evidence["builds"] for component, artifact in build["artifacts"].items()]
        if len(self.evidence["builds"]) == 2:
            self.evidence["comparisons"] = [{"component": component,
                "firstSha256": self.evidence["builds"][0]["artifacts"][component]["sha256"],
                "secondSha256": self.evidence["builds"][1]["artifacts"][component]["sha256"],
                "equal": self.evidence["builds"][0]["artifacts"][component]["sha256"] == self.evidence["builds"][1]["artifacts"][component]["sha256"]}
                for component in ("astrbot", "maibot", "dashboard")]
        self.output.parent.mkdir(parents=True, exist_ok=True)
        dependencies._write_atomic(self.output, json.dumps(self.evidence, ensure_ascii=False, indent=2) + "\n")

    def build_command(self, source: Path, python: Path, output: Path, constraints: Path | None = None) -> list[str]:
        return self.uv_command("build", "--python", python, "--wheel", "--out-dir", output,
                               "--build-constraints", constraints or REPOSITORY / dependencies.BUILD_CONSTRAINTS,
                               "--require-hashes", "--require-build-hashes", "--default-index", "https://pypi.org/simple", source)

    def execute(self):
        try:
            self.evidence["gitCommit"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPOSITORY, text=True).strip()
            self.evidence["gitDirty"] = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=REPOSITORY, text=True).strip())
            self.evidence["sourcePlan"] = source_build.plan(REPOSITORY)
            observed_uv = self.run("uv-version", [str(self.uv), "--no-config", "--version"]).strip()
            if observed_uv.split()[:2] != ["uv", self.proof["uvVersion"]]:
                raise ValueError("Native audit requires the exact pinned uv")
            self.evidence["uvVersion"] = observed_uv
            interpreters = {}
            for component in dependencies.COMPONENTS:
                version = self.proof["python"][component]
                self.run(f"python-install-{component}", self.uv_command("python", "install", version))
                interpreter = self.run(f"python-find-{component}", [str(self.uv), "--no-config", "python", "find", "--managed-python", version]).strip()
                interpreters[component] = Path(interpreter)
                probe = json.loads(self.run(f"python-version-{component}", [interpreter, "-I", "-B", "-c",
                    "import json,sys,platform;print(json.dumps({'version':platform.python_version(),'executable':sys.executable,'platform':sys.platform}))"]))
                if probe["version"] != version:
                    raise ValueError("Observed interpreter patch version differs from the reviewed lock")
                self.evidence["interpreterVersions"][component] = probe
            wheel_sets = []
            for repeat in (1, 2):
                root = self.work / f"build-{repeat}"
                sources = root / "sources"
                for component in dependencies.COMPONENTS:
                    shutil.copytree(REPOSITORY / "vendor" / component, sources / component,
                                    ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__", "*.pyc", ".venv", "dist"))
                onebot = sources / "maibot-onebot" / "_manifest.json"
                onebot.parent.mkdir(parents=True)
                shutil.copyfile(REPOSITORY / "vendor/maibot-onebot/_manifest.json", onebot)
                dependencies.verify_staged(REPOSITORY, sources)
                astr_fixture = sources / "astrbot/astrbot/dashboard/dist/index.html"
                mai_fixture = sources / "maibot/dashboard/dist/index.html"
                for fixture in (astr_fixture, mai_fixture):
                    fixture.parent.mkdir(parents=True, exist_ok=True)
                    fixture.write_bytes(FIXTURE)
                dashboard = root / "dashboard-package"
                source_build.dashboard_package(sources / "maibot", dashboard)
                out = root / "wheels"
                for component, source, python in (("astrbot", sources / "astrbot", interpreters["astrbot"]),
                    ("dashboard", dashboard, interpreters["maibot"]), ("maibot", sources / "maibot", interpreters["maibot"])):
                    self.run(f"build-{repeat}-{component}", self.build_command(source, python, out))
                    dependencies.verify_staged(REPOSITORY, sources)
                versions = {name: self.component_lock["components"][name]["version"] for name in dependencies.COMPONENTS}
                versions["dashboard"] = json.loads((sources / "maibot/dashboard/package.json").read_text())["version"]
                wheels = {component: out / f"{('maibot_dashboard' if component == 'dashboard' else component)}-{version}-py3-none-any.whl"
                          for component, version in versions.items()}
                if set(out.glob("*.whl")) != set(wheels.values()):
                    raise ValueError("Wheel build produced an unexpected artifact file set")
                for component, wheel in wheels.items():
                    source_build.verify_wheel(wheel, "src" if component == "maibot" else ("maibot_dashboard" if component == "dashboard" else "astrbot"), component == "dashboard")
                self.evidence["builds"].append({"repeat": repeat, "artifacts": {
                    component: {"path": str(wheel.relative_to(REPOSITORY)), "sha256": sha256(wheel), "bytes": wheel.stat().st_size}
                    for component, wheel in wheels.items()}, "frontend": "explicit-static-ci-fixture"})
                wheel_sets.append(wheels)
            comparisons = {component: sha256(wheel_sets[0][component]) == sha256(wheel_sets[1][component])
                           for component in ("astrbot", "maibot", "dashboard")}
            self.evidence["repeatBuildEqual"] = comparisons
            if not all(comparisons.values()):
                raise ValueError("Python packaging repeat builds differ; inspect per-wheel hashes")
            bad_constraints = self.work / "wrong-build-hash.txt"
            parsed = dependencies.parse_lock((REPOSITORY / dependencies.BUILD_CONSTRAINTS).read_bytes())
            parsed["hatchling"]["hashes"] = ["0" * 64]
            lines = []
            for name, entry in parsed.items():
                lines.append(f"{name}=={entry['version']} \\")
                lines.extend("    --hash=sha256:" + checksum + (" \\" if i < len(entry["hashes"]) - 1 else "")
                             for i, checksum in enumerate(entry["hashes"]))
            bad_constraints.write_text("\n".join(lines) + "\n", encoding="utf-8")
            negative_out = self.work / "rejected-wheels"
            self.run("reject-backend-hash", self.build_command(self.work / "build-1/sources/astrbot", interpreters["astrbot"], negative_out, bad_constraints),
                     expected_failure=True, failure_contains="Hash mismatch", forbidden_artifacts=negative_out)
            self.evidence["backendHashTamperRejected"] = True
            if self.install:
                for component in dependencies.COMPONENTS:
                    venv = self.work / "venvs" / component
                    self.run(f"venv-{component}", self.uv_command("venv", "--no-project", "--python", interpreters[component], venv))
                    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
                    requirement_file = self.work / f"install-{component}.txt"
                    selected = wheel_sets[0]
                    deps = dependencies.requirements(REPOSITORY, component, requirement_file, platform=self.platform,
                        wheel=selected[component], dashboard_wheel=selected["dashboard"] if component == "maibot" else None)
                    self.evidence.setdefault("installRequirements", {})[component] = deps
                    self.run(f"install-{component}", self.uv_command("pip", "install", "--python", python, "--require-hashes",
                        "--no-deps", "--require-build-hashes", "--build-constraints", REPOSITORY / dependencies.BUILD_CONSTRAINTS,
                        "--default-index", "https://pypi.org/simple", "-r", requirement_file))
                    command = [str(python), "-I", "-B", str(REPOSITORY / "tools/suite/python_dependencies.py"), "check-installed",
                               str(REPOSITORY), component, "--platform", self.platform, "--wheel", str(selected[component])]
                    if component == "maibot":
                        command += ["--dashboard-wheel", str(selected["dashboard"])]
                    self.run(f"check-installed-{component}", command)
                    self.run(f"pip-check-{component}", self.uv_command("pip", "check", "--python", python))
                bad_runtime = self.work / "wrong-runtime-hash.txt"
                bad_runtime.write_text("wheel==0.48.0 --hash=sha256:" + "0" * 64 + "\n", encoding="utf-8")
                self.run("reject-runtime-hash", self.uv_command("pip", "install", "--python", python,
                    "--require-hashes", "--no-deps", "--reinstall", "--default-index", "https://pypi.org/simple", "-r", bad_runtime),
                    expected_failure=True, failure_contains="Hash mismatch")
                self.evidence["runtimeHashTamperRejected"] = True
            if dependencies.plan(REPOSITORY) != self.proof:
                raise ValueError("Python dependency inputs changed during audit")
            self.evidence["result"] = "passed"
        except Exception as error:
            self.evidence["result"] = "failed"
            self.evidence["error"] = str(error)
            self.evidence["errorType"] = type(error).__name__
            raise
        finally:
            self.evidence["completedAt"] = datetime.now(timezone.utc).isoformat()
            self.save()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uv", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--install", action="store_true", help="Also perform frozen local wheel installs and metadata/dependency checks, without starting applications")
    args = parser.parse_args()
    audit = Audit(args.uv, args.output, args.install)
    try:
        audit.execute()
    except Exception as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps({"result": audit.evidence["result"], "evidence": str(audit.output), "scope": SCOPE}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
