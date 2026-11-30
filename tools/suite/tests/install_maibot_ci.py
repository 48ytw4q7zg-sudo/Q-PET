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

from runtime_versions import REPOSITORY, pinned_versions


def main() -> None:
    versions = pinned_versions()
    lock = json.loads((REPOSITORY / "deploy/components.lock.json").read_text("utf-8-sig"))
    python_version = lock["components"]["maibot"]["python"]
    root = REPOSITORY / ".runtime/maibot-backend-ci"
    source, wheels, environment = root / "source", root / "wheels", root / "venv"
    shutil.copytree(REPOSITORY / "vendor/maibot", source,
                    ignore=shutil.ignore_patterns(".git", "node_modules", ".venv", "__pycache__", "*.pyc"))
    subprocess.run(["uv", "build", "--no-config", "--python", python_version, "--wheel",
                    "--out-dir", str(wheels), str(source)], check=True)
    wheel = wheels / f"maibot-{versions['maibot']}-py3-none-any.whl"
    if not wheel.is_file():
        raise RuntimeError("The built MaiBot wheel does not match the pinned version and expected platform.")
    subprocess.run(["uv", "venv", "--python", python_version, str(environment)], check=True)
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run(["uv", "pip", "install", "--python", str(python), str(wheel),
                    f"maibot-dashboard=={versions['maiDashboard']}",
                    f"maibot-plugin-sdk=={versions['maiPluginSdk']}",
                    *lock["components"]["maiOneBot"].get("pythonDependencies", [])], check=True)


if __name__ == "__main__":
    main()
