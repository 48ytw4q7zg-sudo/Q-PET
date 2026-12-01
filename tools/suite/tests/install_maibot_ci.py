"""Build the locked MaiBot backend for the fast real-runtime CI gate.

The complete Windows gate also builds the dashboard. This fast backend gate
uses the exact published dashboard version recorded in its vendored package.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import python_dependencies

from runtime_versions import REPOSITORY, pinned_versions


def main() -> None:
    versions = pinned_versions()
    proof = python_dependencies.plan(REPOSITORY)
    lock = json.loads((REPOSITORY / "deploy/components.lock.json").read_text("utf-8-sig"))
    python_version = lock["components"]["maibot"]["python"]
    root = REPOSITORY / ".runtime/maibot-backend-ci"
    source, wheels, environment = root / "source", root / "wheels", root / "venv"
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("UV_", "PIP_", "PYTHON"))}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", PYTHONIOENCODING="utf-8",
               SOURCE_DATE_EPOCH="946684800")
    uv = ["uv", "--no-config", "--no-cache"]
    actual_uv = subprocess.check_output(["uv", "--version"], text=True, env=env).split()
    if actual_uv[:2] != ["uv", proof["uvVersion"]]:
        raise RuntimeError("The backend CI must use the existing fixed uv version")
    shutil.copytree(REPOSITORY / "vendor/maibot", source,
                    ignore=shutil.ignore_patterns(".git", "node_modules", ".venv", "__pycache__", "*.pyc"))
    constraints = str(REPOSITORY / python_dependencies.BUILD_CONSTRAINTS)
    subprocess.run([*uv, "build", "--python", python_version, "--wheel",
                    "--build-constraints", constraints, "--require-hashes", "--require-build-hashes",
                    "--index-url", "https://pypi.org/simple", "--out-dir", str(wheels), str(source)], check=True, env=env)
    wheel = wheels / f"maibot-{versions['maibot']}-py3-none-any.whl"
    if not wheel.is_file():
        raise RuntimeError("The built MaiBot wheel does not match the pinned version and expected platform.")
    subprocess.run([*uv, "venv", "--no-project", "--python", python_version, str(environment)], check=True, env=env)
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    platform = "windows" if os.name == "nt" else "linux"
    identity = python_dependencies.wheel_identity(wheel, "maibot", versions["maibot"])
    requirements = root / "requirements.txt"
    # This existing fast backend gate intentionally retains the published,
    # hash-locked Dashboard. Production Vendor installs require the local wheel.
    requirements.write_text((REPOSITORY / proof["runtimeLocks"]["maibot"][platform]).read_text("utf-8") +
                            f"\nmaibot @ {wheel.absolute().as_uri()} --hash=sha256:{identity['sha256']}\n", "utf-8")
    subprocess.run([*uv, "pip", "install", "--python", str(python), "--require-hashes", "--no-deps",
                    "--require-build-hashes", "--build-constraints", constraints,
                    "--index-url", "https://pypi.org/simple", "-r", str(requirements)], check=True, env=env)
    python_dependencies.check_environment(REPOSITORY, "maibot", python, platform)
    subprocess.run([*uv, "pip", "check", "--python", str(python)], check=True, env=env)


if __name__ == "__main__":
    main()
