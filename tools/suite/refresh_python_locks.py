"""Explicit maintainer refresh of Python runtime/build locks, never install-time.

Run with the exact uv recorded in deploy/components.lock.json. Existing pins
are retained unless incompatible with new manifests, or --upgrade is requested.
The refreshed receipt is an input review record, not evidence of passing CI.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import python_dependencies as locks


def refresh(repo: Path, uv: Path, *, upgrade: bool = False) -> dict:
    repo = repo.resolve()
    uv = uv.resolve()
    lock = locks._json(locks._read(repo / "deploy/components.lock.json"))
    expected_uv = lock["bootstrap"]["uv"]["version"]
    actual_uv = subprocess.check_output([str(uv), "--version"], text=True).strip().split()
    if len(actual_uv) < 2 or actual_uv[:2] != ["uv", expected_uv]:
        raise ValueError(f"Lock refresh requires uv {expected_uv}")
    python = {name: lock["components"][name]["python"] for name in locks.COMPONENTS}
    python["dashboard"] = python["maibot"]
    additions = ("\n".join([lock["bootstrap"]["maiPluginSdk"]["requirement"],
                             *lock["components"]["maiOneBot"].get("pythonDependencies", [])]) + "\n").encode()
    inputs = {path: locks._read(repo / path) for path in locks.INPUTS if not path.endswith("maibot-additions.in")}
    inputs[f"{locks.DIRECTORY}/maibot-additions.in"] = additions
    # Ignore inherited package-manager policy. Parent-process environment and
    # user/global settings are untouched; no credential values enter output.
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith(("UV_", "PIP_"))}
    common = ["--generate-hashes", "--no-config", "--no-header", "--no-sources",
              "--index-strategy", "first-index", "--default-index", "https://pypi.org/simple", "--quiet"]
    with tempfile.TemporaryDirectory(prefix="qpet-python-lock-refresh-") as temporary:
        staging = Path(temporary)
        for path, data in inputs.items():
            output = staging / path
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(data)
        for path in locks.LOCKS:
            original = repo / path
            target = staging / path
            target.parent.mkdir(parents=True, exist_ok=True)
            if original.is_file() and not upgrade:
                shutil.copyfile(original, target)
        commands = [([f"{locks.DIRECTORY}/build-requirements.in"], python["astrbot"], None, locks.BUILD_CONSTRAINTS)]
        commands.extend(([f"vendor/{component}/pyproject.toml"] +
                         ([f"{locks.DIRECTORY}/maibot-additions.in"] if component == "maibot" else []),
                         python[component], platform, path)
                        for component, platforms in locks.RUNTIME_LOCKS.items() for platform, path in platforms.items())
        for sources, version, platform, path in commands:
            target = "x86_64-pc-windows-msvc" if platform == "windows" else "x86_64-unknown-linux-gnu"
            command = [str(uv), "pip", "compile", *sources, "--python-version", version,
                       *(("--universal",) if platform is None else ("--python-platform", target)),
                       *common, "--output-file", path]
            if upgrade:
                command.append("--upgrade")
            subprocess.run(command, cwd=staging, env=environment, check=True)
        for path, data in inputs.items():
            if not path.endswith("maibot-additions.in") and locks._read(repo / path) != data:
                raise ValueError(f"Source changed while refreshing locks: {path}")
        outputs = {path: locks._read(staging / path) for path in locks.LOCKS}
        for data in outputs.values():
            locks.parse_lock(data)
        record = {"schemaVersion": 1, "uvVersion": expected_uv, "index": "https://pypi.org/simple",
                  "python": python, "platforms": list(locks.PLATFORMS),
                  "inputs": {path: locks.digest(data) for path, data in sorted(inputs.items())},
                  "locks": {path: locks.digest(data) for path, data in sorted(outputs.items())}}
        # Receipt is replaced last. Any interrupted operation is invalid until
        # its matching receipt is written, so an installer cannot trust it.
        for path, data in sorted({**outputs, f"{locks.DIRECTORY}/maibot-additions.in": additions}.items()):
            locks._write_atomic(repo / path, data.decode())
        locks._write_atomic(repo / locks.RECORD, json.dumps(record, indent=2) + "\n")
    return locks.plan(repo)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path)
    parser.add_argument("--uv", required=True, type=Path)
    parser.add_argument("--upgrade", action="store_true", help="Explicitly allow dependency upgrades")
    args = parser.parse_args()
    print(json.dumps(refresh(args.repository, args.uv, upgrade=args.upgrade), indent=2))


if __name__ == "__main__":
    main()
