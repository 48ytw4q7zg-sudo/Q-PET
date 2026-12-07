"""Review-bound Python dependency locks for Q-PET's vendored builds.

This module does not install packages, regenerate a lock implicitly, or touch
instance/plugin data. Locks are platform-specific closures produced by the
pinned uv. A changed upstream input requires an explicit lock refresh/review.
"""
from __future__ import annotations

import argparse
from email.parser import BytesParser
import hashlib
import importlib.metadata
import json
import os
import platform as system_platform
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tempfile
import tomllib
import zipfile

RECORD = "patches/python/lock-inputs.json"
DIRECTORY = "patches/python"
BUILD_CONSTRAINTS = f"{DIRECTORY}/build-constraints.lock.txt"
PLATFORMS = ("windows", "linux")
COMPONENTS = ("astrbot", "maibot")
RUNTIME_LOCKS = {
    component: {platform: f"{DIRECTORY}/{component}-{platform}.lock.txt" for platform in PLATFORMS}
    for component in COMPONENTS
}
INPUTS = {
    "vendor/astrbot/pyproject.toml",
    "vendor/astrbot/scripts/hatch_build.py", "vendor/maibot/pyproject.toml",
    "vendor/maibot/dashboard/package.json", "vendor/maibot-onebot/_manifest.json",
    f"{DIRECTORY}/build-requirements.in", f"{DIRECTORY}/maibot-additions.in",
}
LOCKS = {BUILD_CONSTRAINTS, *(path for platforms in RUNTIME_LOCKS.values() for path in platforms.values())}
PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]*)==([A-Za-z0-9][A-Za-z0-9_.+!-]*)\s*(?:\\)?$")
HASH = re.compile(r"^\s+--hash=sha256:([0-9a-f]{64})\s*(?:\\)?$")


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _plain(path: Path) -> Path:
    path = path.absolute()
    for entry in (path, *path.parents):
        if entry.exists() or entry.is_symlink():
            info = entry.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError(f"Python dependency path uses a link or reparse point: {entry.name}")
    return path


def _read(path: Path) -> bytes:
    path = _plain(path)
    if not path.is_file():
        raise ValueError(f"Missing Python dependency input: {path.name}")
    return path.read_bytes()


def _pairs(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key in Python dependency receipt")
        result[key] = value
    return result


def _json(payload: bytes) -> dict:
    value = json.loads(payload.decode("utf-8-sig"), object_pairs_hook=_pairs)
    if not isinstance(value, dict):
        raise ValueError("Python dependency receipt must be an object")
    return value


def parse_lock(payload: bytes) -> dict[str, dict]:
    """Only accept complete exact pins with SHA-256, never resolver directives."""
    packages: dict[str, dict] = {}
    current = None
    for line in payload.decode("utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        pin = PIN.fullmatch(line)
        if pin:
            name = canonical(pin[1])
            if name in packages:
                raise ValueError(f"Duplicate package in Python lock: {name}")
            current = {"version": pin[2], "hashes": []}
            packages[name] = current
            continue
        match = HASH.fullmatch(line)
        if match and current is not None:
            current["hashes"].append(match[1])
            continue
        raise ValueError("Python lock contains an unpinned, marked, URL, or unexpected requirement")
    if not packages or any(not package["hashes"] for package in packages.values()):
        raise ValueError("Every Python lock entry requires exact version and SHA-256 hashes")
    return packages


def _digest_map(value: object, expected: set[str], label: str) -> dict:
    if not isinstance(value, dict) or set(value) != expected:
        raise ValueError(f"Python dependency {label} file set differs from the reviewed inputs")
    for path, checksum in value.items():
        if (PurePosixPath(path).is_absolute() or ".." in PurePosixPath(path).parts
                or "\\" in path or not isinstance(checksum, str)
                or not re.fullmatch(r"[0-9a-f]{64}", checksum)):
            raise ValueError(f"Invalid Python dependency {label} entry")
    return value


def plan(repo: Path) -> dict:
    record = _json(_read(repo / RECORD))
    if (set(record) != {"schemaVersion", "uvVersion", "index", "python", "platforms", "inputs", "locks"}
            or type(record["schemaVersion"]) is not int or record["schemaVersion"] != 1
            or record["platforms"] != list(PLATFORMS)
            or record["index"] != "https://pypi.org/simple"):
        raise ValueError("Invalid Python dependency receipt schema")
    inputs = _digest_map(record["inputs"], INPUTS, "input")
    locks = _digest_map(record["locks"], LOCKS, "lock")
    for path, expected in {**inputs, **locks}.items():
        if digest(_read(repo / path)) != expected:
            raise ValueError(f"Python dependency checksum mismatch: {path}; refresh and review locks")
    component_lock = _json(_read(repo / "deploy/components.lock.json"))
    versions = {name: component_lock["components"][name]["python"] for name in COMPONENTS}
    versions["dashboard"] = versions["maibot"]
    if record["python"] != versions or record["uvVersion"] != component_lock["bootstrap"]["uv"]["version"]:
        raise ValueError("Python dependency lock does not match the fixed interpreter/toolchain")
    additions = [component_lock["bootstrap"]["maiPluginSdk"]["requirement"],
                 *component_lock["components"]["maiOneBot"].get("pythonDependencies", [])]
    if _read(repo / f"{DIRECTORY}/maibot-additions.in").decode().splitlines() != additions:
        raise ValueError("MaiBot SDK/OneBot dependency additions differ from the component lock")
    parsed = {path: parse_lock(_read(repo / path)) for path in LOCKS}
    backend = parsed[BUILD_CONSTRAINTS]
    if not {"hatchling", "setuptools", "wheel"}.issubset(backend):
        raise ValueError("Python backend lock is incomplete")
    dashboard_version = _json(_read(repo / "vendor/maibot/dashboard/package.json"))["version"]
    for platform in PLATFORMS:
        mai = parsed[RUNTIME_LOCKS["maibot"][platform]]
        if mai.get("maibot-dashboard", {}).get("version") != dashboard_version:
            raise ValueError("Runtime lock does not match the local Dashboard version")
        if mai.get("maibot-plugin-sdk", {}).get("version") != component_lock["bootstrap"]["maiPluginSdk"]["version"]:
            raise ValueError("Runtime lock does not match the pinned MaiBot Plugin SDK")
        if "silk-python" not in mai:
            raise ValueError("Runtime lock omits the bundled OneBot adapter dependency")
    return {
        "fingerprint": digest(json.dumps(record, sort_keys=True, separators=(",", ":")).encode()),
        "uvVersion": record["uvVersion"], "index": record["index"], "python": versions,
        "inputs": dict(sorted(inputs.items())), "locks": dict(sorted(locks.items())),
        "runtimeLocks": RUNTIME_LOCKS, "buildConstraints": BUILD_CONSTRAINTS,
        "backendVersions": {name: entry["version"] for name, entry in sorted(backend.items())},
        "packageCounts": {component: {platform: len(parsed[path]) for platform, path in paths.items()}
                          for component, paths in RUNTIME_LOCKS.items()},
    }


def verify_staged(repo: Path, sources: Path) -> dict:
    proof = plan(repo)
    if sources.resolve().is_relative_to((repo / "vendor").resolve()):
        raise ValueError("Python staging verification requires a separate source staging tree")
    for path, expected in proof["inputs"].items():
        if path.startswith("vendor/") and digest(_read(sources / path.removeprefix("vendor/"))) != expected:
            raise ValueError(f"Staged Python dependency input changed: {path}")
    return proof


def wheel_identity(path: Path, name: str, version: str) -> dict:
    payload = _read(path)
    with zipfile.ZipFile(path) as archive:
        metadata = [member for member in archive.namelist() if member.endswith(".dist-info/METADATA")]
        if len(metadata) != 1:
            raise ValueError("Local wheel must contain exactly one distribution metadata record")
        record = BytesParser().parsebytes(archive.read(metadata[0]))
        if canonical(record.get("Name", "")) != canonical(name) or record.get("Version") != version:
            raise ValueError(f"Local wheel metadata does not match {name}=={version}")
        if name == "maibot-dashboard":
            if "maibot_dashboard/dist/index.html" not in archive.namelist():
                raise ValueError("Local Dashboard wheel has no built index.html")
            if record.get_all("Requires-Dist"):
                raise ValueError("Dashboard gained runtime dependencies; refresh its lock before installing")
    return {"name": canonical(name), "version": version, "sha256": digest(payload), "path": str(path.absolute())}


def _write_atomic(path: Path, text: str) -> None:
    path = _plain(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent,
                                         prefix=f".{path.name}.", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(text)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def requirements(repo: Path, component: str, output: Path, *, platform: str,
                 wheel: Path, dashboard_wheel: Path | None = None) -> dict:
    proof = plan(repo)
    if component not in COMPONENTS or platform not in PLATFORMS:
        raise ValueError("Unsupported Python dependency component or platform")
    for protected in (repo / "vendor", repo / DIRECTORY):
        if output.resolve().is_relative_to(protected.resolve()):
            raise ValueError("Materialized install requirements must not overwrite source inputs/locks")
    component_lock = _json(_read(repo / "deploy/components.lock.json"))
    local = [wheel_identity(wheel, component, component_lock["components"][component]["version"])]
    packages = parse_lock(_read(repo / RUNTIME_LOCKS[component][platform]))
    if component == "maibot":
        if dashboard_wheel is None:
            raise ValueError("MaiBot frozen install requires its locally built Dashboard wheel")
        version = packages.pop("maibot-dashboard")["version"]
        local.append(wheel_identity(dashboard_wheel, "maibot-dashboard", version))
    elif dashboard_wheel is not None:
        raise ValueError("AstrBot does not accept a MaiBot Dashboard wheel")
    lines = ["# Q-PET materialized locked install; generated paths are local to this build.",
             f"# dependency fingerprint: {proof['fingerprint']}"]
    for name, package in packages.items():
        lines.append(f"{name}=={package['version']} \\")
        lines.extend(f"    --hash=sha256:{checksum}" + (" \\" if index < len(package["hashes"]) - 1 else "")
                     for index, checksum in enumerate(package["hashes"]))
    for item in local:
        lines.append(f"{item['name']} @ {Path(item['path']).as_uri()} --hash=sha256:{item['sha256']}")
    text = "\n".join(lines) + "\n"
    _write_atomic(output, text)
    return {"path": str(output.absolute()), "sha256": digest(text.encode()),
            "fingerprint": proof["fingerprint"], "localWheels": local,
            "packageCount": len(packages) + len(local), "python": proof["python"][component]}


def matrix(repo: Path) -> dict:
    proof = plan(repo)
    result = {}
    for component in COMPONENTS:
        manifest = tomllib.loads(_read(repo / f"vendor/{component}/pyproject.toml").decode())
        direct = manifest["project"]["dependencies"]
        direct_names = {canonical(re.match(r"[A-Za-z0-9_.-]+", requirement)[0]) for requirement in direct}
        result[component] = {"python": proof["python"][component], "direct": direct,
                             "backend": manifest["build-system"], "platforms": {}}
        for platform, path in RUNTIME_LOCKS[component].items():
            packages = parse_lock(_read(repo / path))
            result[component]["platforms"][platform] = {
                "lock": path, "sha256": proof["locks"][path],
                "packages": [{"name": name, "version": entry["version"], "direct": name in direct_names,
                              "hashCount": len(entry["hashes"])} for name, entry in packages.items()],
            }
    result["dashboard"] = {"python": proof["python"]["dashboard"], "direct": [], "transitive": [],
                           "backend": {"build-backend": "setuptools.build_meta",
                                       "requires": ["setuptools>=80.9.0", "wheel"]},
                           "localWheelRequired": True, "backendLock": BUILD_CONSTRAINTS}
    return result


def check_environment(repo: Path, component: str, python: Path, platform: str) -> dict:
    proof = plan(repo)
    expected = expected_packages(repo, component, platform)
    code = ("import importlib.metadata,json,platform; "
            "print(json.dumps({'python':platform.python_version(),"
            "'packages':{d.metadata['Name']:d.version for d in importlib.metadata.distributions()}}))")
    observed = json.loads(subprocess.check_output([str(python), "-I", "-B", "-c", code], text=True))
    installed = {canonical(name): version for name, version in observed["packages"].items()}
    if observed["python"] != proof["python"][component]:
        raise ValueError("Installed component uses a different Python version from its lock")
    mismatch = [name for name, version in expected.items() if installed.get(name) != version]
    if mismatch:
        raise ValueError("Installed locked package versions differ: " + ", ".join(sorted(mismatch)))
    return {"component": component, "python": observed["python"], "lockedPackages": len(expected),
            "additionalPackages": sorted(set(installed) - set(expected)), "fingerprint": proof["fingerprint"]}


def expected_packages(repo: Path, component: str, platform: str) -> dict[str, str]:
    plan(repo)
    expected = {name: item["version"] for name, item in
                parse_lock(_read(repo / RUNTIME_LOCKS[component][platform])).items()}
    lock = _json(_read(repo / "deploy/components.lock.json"))
    expected[component] = lock["components"][component]["version"]
    return expected


def check_installed(repo: Path, component: str, platform: str, wheel: Path,
                    dashboard_wheel: Path | None = None) -> dict:
    """Run with the target interpreter. Extra plugin packages are retained."""
    proof = plan(repo)
    expected = expected_packages(repo, component, platform)
    wheel_identity(wheel, component, expected[component])
    if component == "maibot":
        if dashboard_wheel is None:
            raise ValueError("MaiBot installed verification requires its local Dashboard wheel")
        wheel_identity(dashboard_wheel, "maibot-dashboard", expected["maibot-dashboard"])
    installed = {canonical(item.metadata["Name"]): item.version for item in importlib.metadata.distributions()}
    if system_platform.python_version() != proof["python"][component]:
        raise ValueError("Installed component uses a different Python version from its lock")
    mismatch = [name for name, version in expected.items() if installed.get(name) != version]
    if mismatch:
        raise ValueError("Installed locked package versions differ: " + ", ".join(sorted(mismatch)))
    return {"component": component, "python": system_platform.python_version(), "lockedPackages": len(expected),
            "additionalPackages": sorted(set(installed) - set(expected)), "fingerprint": proof["fingerprint"],
            "scope": "versions-only; interpreter files and source/artifact hashes are verified separately"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("plan", "verify", "verify-staged", "requirements", "matrix", "check-env", "check-installed"))
    parser.add_argument("repository", type=Path)
    parser.add_argument("component_or_source", nargs="?")
    parser.add_argument("output", nargs="?", type=Path)
    parser.add_argument("--platform", choices=PLATFORMS, default="windows" if os.name == "nt" else "linux")
    parser.add_argument("--wheel", type=Path)
    parser.add_argument("--dashboard-wheel", type=Path)
    args = parser.parse_args()
    if args.operation in {"plan", "verify"}:
        result = (verify_staged(args.repository, Path(args.component_or_source))
                  if args.operation == "verify" and args.component_or_source else plan(args.repository))
    elif args.operation == "verify-staged":
        if not args.component_or_source:
            parser.error("verify-staged requires a staged source tree")
        result = verify_staged(args.repository, Path(args.component_or_source))
    elif args.operation == "matrix":
        result = matrix(args.repository)
    elif args.operation == "check-installed":
        if args.component_or_source not in COMPONENTS or args.wheel is None:
            parser.error("check-installed requires component and --wheel")
        result = check_installed(args.repository, args.component_or_source, args.platform,
                                 args.wheel, args.dashboard_wheel)
    else:
        if args.component_or_source not in COMPONENTS or args.output is None:
            parser.error("operation requires component and output/interpreter path")
        if args.operation == "requirements":
            if args.wheel is None:
                parser.error("requirements requires --wheel")
            result = requirements(args.repository, args.component_or_source, args.output, platform=args.platform,
                                  wheel=args.wheel, dashboard_wheel=args.dashboard_wheel)
        else:
            result = check_environment(args.repository, args.component_or_source, args.output, args.platform)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        print(f"Python dependency validation failed: {error}", file=sys.stderr)
        raise SystemExit(1)
