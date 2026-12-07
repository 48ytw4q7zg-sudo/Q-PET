"""Validate reviewed LLBot dependency inputs and overlay locks in build staging.

The vendored files remain byte-for-byte upstream snapshots. This helper never
installs packages, runs lifecycle scripts, or reads installed user data.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tempfile

RECORD = "patches/llbot/dependencies/lock-inputs.json"
OVERLAY_DIRECTORY = "patches/llbot/dependencies"
CORE = "llbot-core"
FE = f"{CORE}/src/plugin/internal/service/webui/FE"
MANAGERS = {"node": "24.22.3", "yarn": "4.18.0", "npm": "11.19.1"}
OVERLAYS = {"yarn.lock": f"{CORE}/yarn.lock", "webui.package-lock.json": f"{FE}/package-lock.json"}
BASE_INPUTS = {
    f"{CORE}/package.json", f"{CORE}/.yarnrc.yml", f"{CORE}/yarn.lock", f"{FE}/package.json",
    "llbot-ntqq/package.json", "llbot-ntqq/package-lock.json",
    "llbot-onebot11/package.json", "llbot-onebot11/package-lock.json",
}
CONTROL_FILES = {
    ".npmrc", ".yarnrc", ".yarnrc.yml", ".env.yarn", "npm-shrinkwrap.json", "package-lock.json", "yarn.lock",
    "pnpm-lock.yaml", "pnpm-workspace.yaml", "bun.lock", "bun.lockb",
}


def _hash(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _plain(path: Path) -> Path:
    """Reject links and Windows junctions, including linked parent directories."""
    path = path.absolute()
    for entry in (path, *path.parents):
        if entry.exists() or entry.is_symlink():
            info = entry.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError(f"LLBot dependency input uses an unsafe link: {entry.name}")
    return path


def _read(path: Path) -> bytes:
    try:
        path = _plain(path)
        if not path.is_file():
            raise ValueError(f"Missing LLBot dependency input: {path.name}")
        return path.read_bytes()
    except OSError as error:
        raise ValueError(f"Cannot read LLBot dependency input: {path.name}") from error


def _unique_object(pairs: list) -> dict:
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("Duplicate key in LLBot dependency metadata")
        result[name] = value
    return result


def _json(payload: bytes) -> dict:
    value = json.loads(payload.decode("utf-8-sig"), object_pairs_hook=_unique_object)
    if not isinstance(value, dict):
        raise ValueError("LLBot dependency metadata must be an object")
    return value


def _digest_map(value: object, label: str) -> dict:
    if not isinstance(value, dict) or not value:
        raise ValueError(f"Missing LLBot dependency {label}")
    for name, digest in value.items():
        if (not isinstance(name, str) or not name or "\\" in name or ":" in name
                or PurePosixPath(name).is_absolute() or PurePosixPath(name).as_posix() != name
                or ".." in PurePosixPath(name).parts or "\0" in name
                or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise ValueError(f"Invalid LLBot dependency {label} entry")
    return value


def _workspace_inputs(sources: Path) -> set[str]:
    manifest = _json(_read(sources / CORE / "package.json"))
    if manifest.get("workspaces") != ["packages/*"]:
        raise ValueError("Unreviewed LLBot workspace layout; refresh the dependency locks and receipt")
    if manifest.get("packageManager") != f"yarn@{MANAGERS['yarn']}":
        raise ValueError("LLBot packageManager does not match the reviewed Yarn version")
    packages = _plain(sources / CORE / "packages")
    if not packages.is_dir():
        raise ValueError("Missing LLBot workspace directory")
    inputs = set()
    for directory in sorted(packages.iterdir()):
        _plain(directory)
        candidate = directory / "package.json"
        if directory.is_dir() and (candidate.exists() or candidate.is_symlink()):
            _read(candidate)
            inputs.add(candidate.relative_to(sources).as_posix())
    return inputs


def _check_controls(sources: Path, inputs: set[str], *, staged: bool) -> None:
    """Check only install roots and their component-local configuration ancestry."""
    roots = {str(PurePosixPath(name).parent) for name in inputs if name.endswith("/package.json")}
    directories = {PurePosixPath(".")} if staged else set()
    for relative in roots:
        path = PurePosixPath(relative)
        directories.add(path)
        directories.update(parent for parent in path.parents if parent != PurePosixPath("."))
    allowed = inputs | (set(OVERLAYS.values()) if staged else set())
    for directory in sorted(directories):
        for name in CONTROL_FILES:
            relative = (directory / name).as_posix()
            path = sources / relative
            if path.exists() or path.is_symlink():
                _plain(path)
                if relative not in allowed:
                    raise ValueError(f"Unreviewed LLBot package-manager configuration or lock: {relative}")
        yarn = _plain(sources / directory / ".yarn")
        if yarn.exists():
            if not staged or not yarn.is_dir():
                raise ValueError(f"Unreviewed LLBot Yarn configuration directory: {directory}/.yarn")
            # These are normal install products. Executable plugins, downloaded
            # Yarn releases, patches and SDK shims require a separate review.
            for entry in yarn.iterdir():
                _plain(entry)
                if (entry.name not in {"install-state.gz", "cache", "unplugged"}
                        or (entry.name == "install-state.gz" and not entry.is_file())
                        or (entry.name != "install-state.gz" and not entry.is_dir())):
                    raise ValueError(f"Unreviewed LLBot Yarn configuration: {directory}/.yarn/{entry.name}")


def _validated(repo: Path) -> tuple[dict, dict[str, bytes]]:
    record = _json(_read(repo / RECORD))
    if (set(record) != {"schemaVersion", "managers", "inputs", "overlays"}
            or type(record["schemaVersion"]) is not int or record["schemaVersion"] != 1
            or record["managers"] != MANAGERS):
        raise ValueError("Invalid LLBot dependency receipt schema or package-manager versions")
    inputs = _digest_map(record["inputs"], "inputs")
    overlays = _digest_map(record["overlays"], "overlays")
    if set(overlays) != set(OVERLAYS):
        raise ValueError("The LLBot dependency receipt must bind both reviewed lock overlays")
    sources = _plain(repo / "vendor")
    relative_inputs = BASE_INPUTS | _workspace_inputs(sources)
    if set(inputs) != {f"vendor/{name}" for name in relative_inputs}:
        raise ValueError("LLBot dependency input set differs from the reviewed workspace manifests")
    _check_controls(sources, relative_inputs, staged=False)
    for name, expected in inputs.items():
        if _hash(_read(repo / name)) != expected:
            raise ValueError(f"LLBot dependency input checksum mismatch: {name}")
    payloads = {}
    for name, expected in overlays.items():
        payloads[name] = _read(repo / OVERLAY_DIRECTORY / name)
        if _hash(payloads[name]) != expected:
            raise ValueError(f"LLBot dependency overlay checksum mismatch: {name}")
    fingerprint = _hash(json.dumps(record, sort_keys=True, separators=(",", ":")).encode())
    return {"fingerprint": fingerprint, "managers": dict(MANAGERS),
            "inputs": dict(sorted(inputs.items())), "overlays": dict(sorted(overlays.items()))}, payloads


def plan(repo: Path) -> dict:
    return _validated(repo)[0]


def _staged(repo: Path, destination: Path, proof: dict, *, before_overlay: bool) -> None:
    destination = _plain(destination)
    if not destination.is_dir():
        raise ValueError("LLBot dependency staging requires an existing source directory")
    for protected in (repo / "vendor", repo / OVERLAY_DIRECTORY):
        protected = protected.resolve()
        if destination.resolve().is_relative_to(protected) or protected.is_relative_to(destination.resolve()):
            raise ValueError("LLBot dependency staging must not overlap the vendored inputs or reviewed locks")
    inputs = {name.removeprefix("vendor/"): digest for name, digest in proof["inputs"].items()}
    if set(inputs) != BASE_INPUTS | _workspace_inputs(destination):
        raise ValueError("Staged LLBot workspace input set differs from the reviewed manifests")
    _check_controls(destination, set(inputs), staged=True)
    overlaid = {target: proof["overlays"][name] for name, target in OVERLAYS.items()}
    for name, expected in inputs.items():
        accepted = {expected} if before_overlay else {overlaid.get(name, expected)}
        if before_overlay and name in overlaid:
            accepted.add(overlaid[name])
        if _hash(_read(destination / name)) not in accepted:
            raise ValueError(f"Staged LLBot dependency input checksum mismatch: {name}")
    for name, expected in overlaid.items():
        path = destination / name
        if before_overlay and name not in inputs and not path.exists() and not path.is_symlink():
            _plain(path)
            continue
        if name not in inputs and _hash(_read(path)) != expected:
            raise ValueError(f"Staged LLBot dependency overlay checksum mismatch: {name}")


def stage(repo: Path, destination: Path) -> dict:
    proof, payloads = _validated(repo)
    _staged(repo, destination, proof, before_overlay=True)
    # All source, manifest, configuration, and destination checks finish before
    # either lock is written. Only disposable build staging is ever modified.
    pending = []
    try:
        for name, target in OVERLAYS.items():
            path = destination / target
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".qpet-lock-", delete=False) as output:
                temporary = Path(output.name)
                pending.append((temporary, path))
                output.write(payloads[name])
        # Replace files rather than writing through a possible hard-linked
        # staging copy. This preserves the original vendor inode as well.
        for temporary, path in pending:
            os.replace(temporary, path)
    finally:
        for temporary, _ in pending:
            temporary.unlink(missing_ok=True)
    return proof


def verify(repo: Path, destination: Path) -> dict:
    proof = plan(repo)
    _staged(repo, destination, proof, before_overlay=False)
    return proof


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["plan", "stage", "verify"])
    parser.add_argument("repo", type=Path)
    parser.add_argument("destination", nargs="?", type=Path)
    args = parser.parse_args()
    if args.operation != "plan" and args.destination is None:
        parser.error("stage and verify require the existing source staging directory")
    if args.operation == "plan":
        proof = plan(args.repo)
    else:
        proof = {"stage": stage, "verify": verify}[args.operation](args.repo, args.destination)
    print(json.dumps(proof, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, UnicodeError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
