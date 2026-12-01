"""Portable, deterministic staging and verification for the Windows source builder.

This helper never downloads, executes upstream code, or traverses runtime data.
The PowerShell builder owns toolchain provisioning and the actual build commands.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from source_redactions import RECORD as REDACTION_RECORD, verify_repository as verify_source_redactions
sys.path.insert(0, str(Path(__file__).resolve().parent))
import llbot_dependencies
import python_dependencies

SOURCES = {
    "llbot": "llbot-core", "ntqq": "llbot-ntqq", "onebot11": "llbot-onebot11",
    "astrbot": "astrbot", "maibot": "maibot", "maiOneBot": "maibot-onebot",
}
EXCLUDED = {".git", "node_modules", ".venv", "__pycache__", ".runtime", ".pytest_cache"}


def source_files(root: Path):
    for directory, directories, filenames in os.walk(root, followlinks=False):
        directories[:] = sorted(name for name in directories if name not in EXCLUDED)
        for name in sorted(filenames):
            if name.endswith((".pyc", ".pyo")):
                continue
            path = Path(directory) / name
            if path.is_symlink():
                resolved = path.resolve(strict=True)
                if not resolved.is_relative_to(root.resolve()):
                    raise ValueError(f"Source link escapes its component: {path}")
            yield path


def content(path: Path) -> bytes:
    # A checkout on Windows represents Git links as their target text. Treat
    # the Linux link identically so the same source has the same fingerprint.
    return os.readlink(path).encode("utf-8") if path.is_symlink() else path.read_bytes()


def fingerprint(root: Path) -> dict:
    digest, count, total = hashlib.sha256(), 0, 0
    if not root.is_dir():
        raise ValueError(f"Missing vendored source: {root}")
    for path in sorted(source_files(root), key=lambda p: p.relative_to(root).as_posix()):
        relative = path.relative_to(root).as_posix()
        payload = content(path)
        digest.update(relative.encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(payload).digest())
        count += 1
        total += len(payload)
    if not count:
        raise ValueError(f"Empty vendored source: {root}")
    return {"sha256": digest.hexdigest(), "files": count, "bytes": total}


def plan(repo: Path) -> dict:
    verify_source_redactions(repo)
    dependencies = llbot_dependencies.plan(repo)
    python_dependencies_proof = python_dependencies.plan(repo)
    lock = json.loads((repo / "deploy/components.lock.json").read_text("utf-8-sig"))
    sources = {}
    for component, directory in SOURCES.items():
        sources[component] = {
            "directory": f"vendor/{directory}",
            "version": lock["components"][component]["version"],
            "upstreamCommit": lock["components"][component]["sourceCommit"],
            **fingerprint(repo / "vendor" / directory),
        }
    build_inputs = {"sources": sources, "bootstrap": lock["bootstrap"], "llbotDependencies": dependencies,
                    "pythonDependencies": python_dependencies_proof,
                    "componentLock": hashlib.sha256((repo / "deploy/components.lock.json").read_bytes()).hexdigest()}
    for name in ["tools/Build-QPetSources.ps1", "tools/suite/QPetSourceBuild.psm1", "tools/suite/source_build.py",
                 "tools/suite/check_llbot_modules.mjs", "tools/source_redactions.py", REDACTION_RECORD,
                 "tools/suite/llbot_dependencies.py", llbot_dependencies.RECORD,
                 "tools/suite/python_dependencies.py", "tools/suite/QPetPythonBuild.ps1",
                 "tools/suite/QPetPythonIdentity.ps1", "tools/suite/QPetSuite.psm1", "tools/Install-QPetSuite.ps1",
                 python_dependencies.RECORD, *sorted(python_dependencies.LOCKS),
                 *[f"{llbot_dependencies.OVERLAY_DIRECTORY}/{name}" for name in llbot_dependencies.OVERLAYS]]:
        build_inputs[name] = hashlib.sha256((repo / name).read_bytes()).hexdigest()
    build_id = hashlib.sha256(json.dumps(build_inputs, sort_keys=True).encode()).hexdigest()
    return {"schemaVersion": 1, "sourceMode": "Vendor", "buildId": build_id, "sources": sources,
            "llbotDependencies": dependencies, "pythonDependencies": python_dependencies_proof}


def stage(repo: Path, destination: Path) -> None:
    verify_source_redactions(repo)
    llbot_dependencies.plan(repo)
    python_dependencies.plan(repo)
    if destination.exists():
        raise ValueError("Refusing to overwrite an existing source staging directory")
    for directory in SOURCES.values():
        root = repo / "vendor" / directory
        for path in source_files(root):
            target = destination / directory / path.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            # Documentation symlinks are materialized; no privilege or developer
            # mode is needed on Windows. Their fingerprint still uses Git text.
            shutil.copyfile(path, target, follow_symlinks=True)
    llbot_dependencies.stage(repo, destination)
    python_dependencies.verify_staged(repo, destination)


def dashboard_package(source: Path, destination: Path) -> None:
    version = json.loads((source / "dashboard/package.json").read_text("utf-8"))["version"]
    dist = source / "dashboard/dist"
    if not (dist / "index.html").is_file():
        raise ValueError("MaiBot dashboard build did not produce index.html")
    package = destination / "maibot_dashboard"
    package.mkdir(parents=True, exist_ok=False)
    shutil.copytree(dist, package / "dist")
    (package / "__init__.py").write_text('from .resources import get_dist_path\n\n__all__ = ["get_dist_path"]\n', "utf-8")
    (package / "resources.py").write_text('from pathlib import Path\n\ndef get_dist_path() -> Path:\n    return Path(__file__).parent / "dist"\n', "utf-8")
    (destination / "README.md").write_text("# MaiBot Dashboard\nBuilt from the Q-PET vendored MaiBot source.\n", "utf-8")
    shutil.copyfile(source / "LICENSE", destination / "LICENSE")
    (destination / "pyproject.toml").write_text(f'''[project]
name = "maibot-dashboard"
version = "{version}"
description = "MaiBot WebUI static assets built from Q-PET vendored source"
readme = "README.md"
requires-python = ">=3.10"
license = "GPL-3.0"
[build-system]
requires = ["setuptools>=80.9.0", "wheel"]
build-backend = "setuptools.build_meta"
[tool.setuptools]
include-package-data = true
[tool.setuptools.packages.find]
where = ["."]
include = ["maibot_dashboard"]
exclude = ["maibot_dashboard.dist*"]
[tool.setuptools.package-data]
maibot_dashboard = ["dist/**"]
''', "utf-8")


def verify_wheel(path: Path, package: str, dashboard: bool = False) -> None:
    with zipfile.ZipFile(path) as wheel:
        names = wheel.namelist()
        required = f"{package}/" + ("dist/index.html" if dashboard else "__init__.py")
        if required not in names:
            raise ValueError(f"Local wheel lacks {required}: {path.name}")
        if package == "astrbot" and "astrbot/dashboard/dist/index.html" not in names:
            raise ValueError("AstrBot local wheel does not contain its locally built dashboard")


def artifact_manifest(directory: Path, output: Path) -> None:
    files = {}
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"Runtime build contains an unexpected symlink: {path}")
        if path.is_file():
            files[path.relative_to(directory).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    if not files:
        raise ValueError("Build produced no artifacts")
    output.write_text(json.dumps(files, indent=2) + "\n", "utf-8")


def verify_artifacts(directory: Path, manifest: Path, strict: bool = False) -> None:
    files = json.loads(manifest.read_text("utf-8-sig"))
    if not isinstance(files, dict) or not files:
        raise ValueError("Empty build artifact manifest")
    if strict:
        actual = set()
        for path in (directory, *directory.rglob("*")):
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError(f"Build artifact cache contains an unexpected link: {path}")
            if path.is_file():
                actual.add(path.relative_to(directory).as_posix())
            elif not path.is_dir():
                raise ValueError(f"Build artifact cache contains an unexpected file type: {path}")
        if actual != set(files):
            raise ValueError("Build artifact cache file set differs from its manifest (missing or unexpected files)")
    for name, digest in files.items():
        path = directory / name
        if not path.resolve().is_relative_to(directory.resolve()) or not path.is_file():
            raise ValueError(f"Missing or unsafe build artifact: {name}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Build artifact checksum mismatch: {name}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["plan", "stage", "dashboard", "manifest", "verify", "wheel"])
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", nargs="?", type=Path)
    parser.add_argument("--package")
    parser.add_argument("--dashboard", action="store_true")
    parser.add_argument("--strict", action="store_true", help="Require the exact cache file set, with no links")
    args = parser.parse_args()
    if args.operation == "plan":
        print(json.dumps(plan(args.source), indent=2))
    elif args.operation == "stage":
        stage(args.source, args.destination)
    elif args.operation == "dashboard":
        dashboard_package(args.source, args.destination)
    elif args.operation == "manifest":
        artifact_manifest(args.source, args.destination)
    elif args.operation == "verify":
        verify_artifacts(args.source, args.destination, strict=args.strict)
    else:
        verify_wheel(args.source, args.package, args.dashboard)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, zipfile.BadZipFile) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
