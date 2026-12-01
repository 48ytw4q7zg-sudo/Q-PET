"""Generate an offline CycloneDX sidecar and verify a Q-PET release ZIP/directory.

The existing release_package validator remains the authority for the ledger and
Git blob/mode consistency. This extension adds strict filesystem boundaries and
an external trust anchor, then reproduces the SBOM from verified source bytes.
It never executes scripts from the package or performs online resolution.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

import release_package
import sbom_inventory as inventory

MAX_FILES = 250_000
MAX_TOTAL_BYTES = 4 * 1024 ** 3
MAX_FILE_BYTES = 512 * 1024 ** 2
RESERVED = re.compile(r"^(?:CON|CONIN\$|CONOUT\$|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³])(?:\.|$)", re.I)


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def json_object(payload: bytes) -> dict:
    value = json.loads(payload.decode("utf-8-sig"), object_pairs_hook=inventory.unique_object)
    if not isinstance(value, dict):
        raise ValueError("Release metadata must be a JSON object")
    return value


def safe_relative(name: str) -> None:
    path = PurePosixPath(name)
    if (not name or path.is_absolute() or path.as_posix() != name or ".." in path.parts
            or any(part in {"", ".", ".."} or part.endswith((".", " ")) or RESERVED.match(part)
                   or any(ord(character) < 32 or character in '<>:"\\|?*' for character in part)
                   for part in name.split("/"))):
        raise ValueError(f"Unsafe/noncanonical release path: {name}")
    if path.parts[0].casefold() in {".git", ".runtime"}:
        raise ValueError("Private Git/runtime data must not be packaged")


def plain_ancestors(path: Path) -> None:
    for part in (path.absolute(), *path.absolute().parents):
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Release root/archive must not traverse a link or reparse point")


def inspect_zip(archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    """Additional checks before any package bytes are materialized or parsed."""
    files, seen, directories = {}, set(), set()
    total = 0
    if len(archive.infolist()) > MAX_FILES:
        raise ValueError("Release has too many archive entries")
    for member in archive.infolist():
        name = member.filename
        if member.orig_filename != name:
            raise ValueError("Archive member name contains a truncated NUL suffix")
        if not name.startswith(release_package.PREFIX):
            raise ValueError("Release entry is outside Q-PET-Suite/")
        relative = name[len(release_package.PREFIX):]
        if name == release_package.PREFIX and member.is_dir():
            key = ""
        else:
            relative = relative[:-1] if member.is_dir() else relative
            safe_relative(relative)
            key = relative.casefold()
        if key in seen:
            raise ValueError("Duplicate or case-colliding release entry")
        seen.add(key)
        if member.flag_bits & 1:
            raise ValueError("Encrypted release members are not supported")
        mode = stat.S_IFMT(member.external_attr >> 16)
        if mode not in {0, stat.S_IFREG, stat.S_IFLNK, stat.S_IFDIR}:
            raise ValueError("Release contains a special/device file")
        if member.is_dir():
            if mode == stat.S_IFLNK:
                raise ValueError("Archive directory entry is a symlink")
            directories.add(relative)
        else:
            if mode == stat.S_IFDIR:
                raise ValueError("Archive file has directory mode")
            total += member.file_size
            if member.file_size > MAX_FILE_BYTES or total > MAX_TOTAL_BYTES:
                raise ValueError("Release exceeds verification size limits")
            if relative in release_package.GENERATED and mode == stat.S_IFLNK:
                raise ValueError("Generated release metadata must not be a symlink")
            files[relative] = member
    parents = {parent.as_posix() for name in files for parent in PurePosixPath(name).parents
               if parent.as_posix() != "."}
    # Windows also folds every implicit directory prefix. Checking only complete
    # member names misses `Foo` + `foo/child`, or `Dir/a` + `dir/b`.
    canonical_prefixes = {}
    for name in sorted(set(files) | parents | (directories - {""})):
        key = name.casefold()
        if key in canonical_prefixes and canonical_prefixes[key] != name:
            raise ValueError("Case-colliding explicit/implicit release directory")
        canonical_prefixes[key] = name
    if directories - parents - {""}:
        raise ValueError("Release contains extra empty/unlisted directories")
    for name in files:
        if any(parent.as_posix() in files for parent in PurePosixPath(name).parents):
            raise ValueError("Release file/link is traversed by another member")
    return files


def directory_zip(root: Path, output: Path) -> None:
    """Snapshot directory entries without following links; reuse ZIP verifier."""
    plain_ancestors(root)
    count, total = 0, 0
    with zipfile.ZipFile(output, "w", zipfile.ZIP_STORED) as archive:
        for directory, directories, filenames in os.walk(root, followlinks=False):
            base = Path(directory)
            for name in sorted(directories + filenames):
                path = base / name
                relative = path.relative_to(root).as_posix()
                safe_relative(relative)
                info = path.lstat()
                linked = stat.S_ISLNK(info.st_mode)
                reparse = getattr(info, "st_file_attributes", 0) & 0x400
                if reparse and not linked:
                    raise ValueError("Release directory contains a junction/reparse point")
                if linked and name in directories:
                    directories.remove(name)
                if stat.S_ISDIR(info.st_mode) and not linked:
                    entry = zipfile.ZipInfo(release_package.PREFIX + relative + "/")
                    entry.create_system, entry.external_attr = 3, (stat.S_IFDIR | 0o755) << 16
                    archive.writestr(entry, b"")
                    continue
                if not linked and not stat.S_ISREG(info.st_mode):
                    raise ValueError("Release directory contains a special file")
                count += 1
                size = len(os.readlink(path).encode()) if linked else info.st_size
                total += size
                if count > MAX_FILES or size > MAX_FILE_BYTES or total > MAX_TOTAL_BYTES:
                    raise ValueError("Release directory exceeds verification size limits")
                entry = zipfile.ZipInfo(release_package.PREFIX + relative)
                entry.create_system = 3
                entry.external_attr = (stat.S_IFLNK | 0o777 if linked else stat.S_IFREG | 0o644) << 16
                if linked:
                    archive.writestr(entry, os.readlink(path).encode("utf-8"))
                else:
                    with path.open("rb") as source, archive.open(entry, "w") as target:
                        shutil.copyfileobj(source, target)


@contextmanager
def as_archive(path: Path):
    plain_ancestors(path)
    if path.is_dir():
        with tempfile.TemporaryDirectory(prefix="qpet-release-dir-") as temporary:
            snapshot = Path(temporary) / "release.zip"
            directory_zip(path, snapshot)
            yield snapshot
    elif path.is_file():
        # Hash, inspect and legacy verification must observe the same bytes,
        # even if a producer replaces the original archive during verification.
        with tempfile.TemporaryDirectory(prefix="qpet-release-zip-") as temporary:
            snapshot = Path(temporary) / "release.zip"
            shutil.copyfile(path, snapshot)
            yield snapshot
    else:
        raise ValueError("Release path must be a ZIP or extracted Q-PET-Suite directory")


def materialize(archive: zipfile.ZipFile, files: dict, root: Path, selected: set[str]) -> None:
    """Create inert regular files only, including literal Git symlink targets."""
    for name in sorted(selected):
        safe_relative(name)
        destination = root / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(files[name]) as source, destination.open("xb") as target:
            shutil.copyfileobj(source, target)


def git_index(repository: Path, commit: str, temporary: Path) -> dict:
    output = temporary / "expected-git-index.json"
    release_package.export_index(repository, commit, output)
    return inventory.read_json(output)


def check_index(index: dict, files: dict) -> None:
    if type(index.get("schemaVersion")) is not int or index["schemaVersion"] != 1 or not isinstance(index.get("files"), dict):
        raise ValueError("Invalid release Git index")
    for name in index["files"]:
        safe_relative(name)
    if set(index["files"]) != set(files) - release_package.GENERATED:
        raise ValueError("Release Git index file set differs from package")


def split_ps_literals(text: str, separator: str) -> list[str]:
    """Split a known packaging data literal, never evaluate PowerShell code."""
    result, start, quoted, depth, position = [], 0, False, 0, 0
    while position < len(text):
        character = text[position]
        if character == "'":
            if quoted and position + 1 < len(text) and text[position + 1] == "'":
                position += 2
                continue
            quoted = not quoted
        elif not quoted:
            if character == "(":
                depth += 1
            elif character == ")":
                depth -= 1
            elif character == separator and depth == 0:
                result.append(text[start:position].strip())
                start = position + 1
        position += 1
    if quoted or depth != 0:
        raise ValueError("Unsupported release metadata template")
    result.append(text[start:].strip())
    return result


def ps_data_literal(value: str):
    if re.fullmatch(r"[0-9]+", value):
        return int(value)
    if re.fullmatch(r"'(?:[^']|'')*'", value):
        return value[1:-1].replace("''", "'")
    if value.startswith("@(") and value.endswith(")"):
        return [ps_data_literal(item) for item in split_ps_literals(value[2:-1], ",")]
    raise ValueError("Release template changed to an unsupported data expression; review the verifier")


def verify_generated(archive: zipfile.ZipFile, files: dict, manifest: dict, commit: str, version: str) -> None:
    """Bind generated instructions/static metadata to the trusted packaging source.

    Branch and creation time are runtime annotations, so only their formats can
    be established without an independently approved whole-archive digest.
    """
    name = "tools/New-QPetReleasePackage.ps1"
    if name not in files:
        raise ValueError("Missing trusted release packaging template")
    script = archive.read(files[name]).decode("utf-8-sig").replace("\r\n", "\n")
    here = re.search(r"(?m)^\$startHere=@'\n(.*?)\n'@\s*$", script, re.S)
    metadata = re.search(r"(?m)^\$manifest=\[ordered\]@\{([^\n]+)\}\s*$", script)
    if not here or not metadata:
        raise ValueError("Release metadata template changed; review the verifier")
    actual_start = archive.read(files["START-HERE.txt"]).decode("utf-8")
    if actual_start.replace("\r\n", "\n") != here[1]:
        raise ValueError("START-HERE instructions differ from the trusted source template")
    expected, dynamic = {}, set()
    for field in split_ps_literals(metadata[1], ";"):
        key, separator, value = field.partition("=")
        if not separator or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", key) or key in expected or key in dynamic:
            raise ValueError("Unsupported release metadata template field")
        if value == "$Version":
            expected[key] = version
        elif value == "$commit":
            expected[key] = commit
        elif key == "branch" and value == "$branch":
            dynamic.add(key)
        elif key == "createdUtc" and value == "[DateTime]::UtcNow.ToString('o')":
            dynamic.add(key)
        else:
            expected[key] = ps_data_literal(value)
    if (set(manifest) != set(expected) | dynamic
            or any(inventory.canonical_json(manifest[key]) != inventory.canonical_json(value) for key, value in expected.items())):
        raise ValueError("Generated release manifest differs from its trusted source template")
    if "branch" in dynamic:
        branch = manifest["branch"]
        if not isinstance(branch, str) or len(branch) > 255 or any(ord(character) < 33 or character in "~^:?*[\\" for character in branch):
            raise ValueError("Invalid generated release branch annotation")
    if "createdUtc" in dynamic:
        created = manifest["createdUtc"]
        if not isinstance(created, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{7}Z", created):
            raise ValueError("Invalid generated release timestamp annotation")
        datetime.fromisoformat(created.replace("Z", "+00:00"))


def generate(repository: Path, commit: str, version: str) -> dict:
    """Generate from the immutable Git tree, regardless of working-tree edits."""
    with tempfile.TemporaryDirectory(prefix="qpet-sbom-source-") as temporary:
        base = Path(temporary)
        index = git_index(repository, commit, base)
        archive = base / "source.zip"
        subprocess.run(["git", "-C", str(repository), "-c", "core.hooksPath=", "archive", "--format=zip",
                        "--prefix=" + release_package.PREFIX, "--output=" + str(archive), commit],
                       check=True, capture_output=True)
        source = base / "source"
        source.mkdir()
        with zipfile.ZipFile(archive) as package:
            files = inspect_zip(package)
            if set(files) != set(index["files"]):
                raise ValueError("Git archive differs from the immutable source index")
            for name, record in index["files"].items():
                payload = package.read(files[name])
                if hashlib.sha1(b"blob " + str(len(payload)).encode() + b"\0" + payload).hexdigest() != record["blob"]:
                    raise ValueError("Git archive substituted source bytes")
            materialize(package, files, source, set(files))
        return inventory.create(source, commit, version, index)


def verify_release(path: Path, sbom: Path, commit: str, version: str, *,
                   repository: Path | None = None, expected_sbom_sha256: str | None = None,
                   expected_archive_sha256: str | None = None) -> dict:
    if not repository and not expected_sbom_sha256:
        raise ValueError("Provide an external trust anchor: --repository or an independently approved --sbom-sha256")
    plain_ancestors(sbom)
    supplied_bytes = sbom.read_bytes()
    sbom_sha = inventory.sha256(supplied_bytes)
    if expected_sbom_sha256 is not None:
        if not re.fullmatch(r"[0-9a-f]{64}", expected_sbom_sha256) or sbom_sha != expected_sbom_sha256:
            raise ValueError("SBOM differs from the externally approved SHA-256")
    supplied = json_object(supplied_bytes)
    is_directory = path.is_dir()
    with as_archive(path) as archive, tempfile.TemporaryDirectory(prefix="qpet-release-check-") as temporary:
        base = Path(temporary)
        archive_sha = None if is_directory else sha256_file(archive)
        if expected_archive_sha256 is not None:
            if (is_directory or not re.fullmatch(r"[0-9a-f]{64}", expected_archive_sha256)
                    or archive_sha != expected_archive_sha256):
                raise ValueError("Release ZIP differs from the externally approved archive SHA-256")
        with zipfile.ZipFile(archive) as package:
            files = inspect_zip(package)
            for name in ("RELEASE-MANIFEST.json", "RELEASE-GIT-INDEX.json"):
                if name not in files:
                    raise ValueError("Missing generated release metadata")
            manifest = json_object(package.read(files["RELEASE-MANIFEST.json"]))
            index = json_object(package.read(files["RELEASE-GIT-INDEX.json"]))
            check_index(index, files)
            if (manifest.get("commit") != commit or manifest.get("version") != version or index.get("commit") != commit):
                raise ValueError("Release metadata identity differs from the selected commit/version")
            if repository is not None and inventory.canonical_json(git_index(repository, commit, base)) != inventory.canonical_json(index):
                raise ValueError("Packaged Git index differs from the externally trusted commit tree")
            count = release_package.verify(archive, commit, version)
            verify_generated(package, files, manifest, commit, version)
            # Safe source links are allowed only in the exact Git index. They are
            # analyzed as literal text, never followed while generating the BOM.
            source = base / "source"
            source.mkdir()
            materialize(package, files, source, set(index["files"]))
        expected = inventory.create(source, commit, version, index)
        if inventory.canonical_json(supplied) != inventory.canonical_json(expected):
            raise ValueError("SBOM identity/content differs from the verified release source and lock inventory")
        meta = inventory.property_map(expected["metadata"])
        return {"schemaVersion": 1, "result": "passed", "scope": "committed-source integrity, template-bound release metadata and pre-build SBOM",
                "inputKind": "directory" if is_directory else "zip", "sourceCommit": commit, "releaseVersion": version,
                "verifiedLedgerFiles": count, "sourceBuildId": meta["qpet:source:buildId"],
                "gitIndexSha256": meta["qpet:source:gitIndexSha256"], "sbomSha256": sbom_sha,
                "archiveSha256": archive_sha,
                "trustAnchor": {"gitCommitInSuppliedRepository": repository is not None,
                                "independentlyApprovedSbomSha256": expected_sbom_sha256 is not None,
                                "independentlyApprovedArchiveSha256": expected_archive_sha256 is not None},
                "generatedMetadata": {"staticFieldsAndInstructions": "matched-trusted-source-template",
                                      "branchAndCreatedUtc": "format-checked; original values require approved archive SHA256"},
                "components": len(expected["components"]),
                "coverageGaps": json.loads(meta["qpet:sbom:coverageGaps"]),
                "limitations": ["No online origin/signature verification; the caller must select a trusted commit/repository or approved SBOM hash.",
                                "The sidecar describes committed build inputs, not all installed/native/plugin components.",
                                "Directory results describe the captured snapshot; concurrently changing directories must be quiesced."]}


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    create = commands.add_parser("generate", help="Generate a deterministic SBOM from an immutable Git commit")
    create.add_argument("--repository", type=Path, required=True)
    create.add_argument("--commit", required=True)
    create.add_argument("--version", required=True)
    create.add_argument("--output", type=Path, required=True)
    verify = commands.add_parser("verify-release", help="Verify a ZIP or extracted Q-PET-Suite root against a trusted SBOM")
    verify.add_argument("release", type=Path)
    verify.add_argument("--sbom", type=Path, required=True)
    verify.add_argument("--commit", required=True)
    verify.add_argument("--version", required=True)
    verify.add_argument("--repository", type=Path)
    verify.add_argument("--sbom-sha256")
    verify.add_argument("--archive-sha256", help="Independently approved exact ZIP digest (not available for an extracted directory)")
    verify.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        if args.operation == "generate":
            result = generate(args.repository, args.commit, args.version)
            write_json(args.output, result)
            print(f"Wrote CycloneDX 1.6 pre-build SBOM: {len(result['components'])} component records; coverage is explicitly incomplete")
        else:
            result = verify_release(args.release, args.sbom, args.commit, args.version,
                                    repository=args.repository, expected_sbom_sha256=args.sbom_sha256,
                                    expected_archive_sha256=args.archive_sha256)
            if args.output:
                write_json(args.output, result)
            print(f"Verified {result['inputKind']}: {result['verifiedLedgerFiles']} source checksums and {result['components']} SBOM component records")
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        if args.operation == "verify-release" and args.output:
            write_json(args.output, {"schemaVersion": 1, "result": "failed", "reason": str(error),
                                     "sourceCommit": args.commit, "releaseVersion": args.version})
        print(f"SBOM/release verification failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
