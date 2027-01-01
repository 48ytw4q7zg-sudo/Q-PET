"""Verify the actual source installer ZIP before it can become a release asset."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import posixpath
import stat
import subprocess
import zipfile

PREFIX = "Q-PET-Suite/"
MAX_ARCHIVE_ENTRIES = 250_000
MAX_TOTAL_UNCOMPRESSED_BYTES = 4 * 1024 * 1024 * 1024
MAX_ENTRY_UNCOMPRESSED_BYTES = 1 * 1024 * 1024 * 1024
MAX_ENTRY_COMPRESSION_RATIO = 1_000
MIN_RATIO_CHECK_BYTES = 1024 * 1024
GENERATED = {"RELEASE-MANIFEST.json", "RELEASE-GIT-INDEX.json", "START-HERE.txt"}
VENDORS = ("llbot-core", "llbot-ntqq", "llbot-onebot11", "astrbot", "maibot", "maibot-onebot")
REQUIRED = {
    "Install-QPetSuite.cmd", "Start-QPetSuite.cmd", "INSTALL-WINDOWS.md",
    "panel/QPet.Panel.csproj", "tools/Install-QPetSuite.ps1", "tools/Start-QPetSuite.ps1",
    "tools/Stop-QPetSuite.ps1", "tools/suite/source_build.py", "deploy/components.lock.json",
}


def export_index(repository: Path, commit: str, output: Path) -> None:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Invalid immutable source commit")
    raw = subprocess.check_output(["git", "-C", str(repository), "-c", "core.hooksPath=", "ls-tree", "-rz", commit])
    entries = {}
    for item in raw.split(b"\0"):
        if not item:
            continue
        header, name = item.split(b"\t", 1)
        mode, kind, blob = header.decode("ascii").split()
        name = name.decode("utf-8")
        if kind != "blob" or mode not in {"100644", "100755", "120000"}:
            raise ValueError("Release source contains an unsupported Git object")
        entries[name] = {"mode": mode, "blob": blob}
    output.write_text(json.dumps({"schemaVersion": 1, "commit": commit, "files": entries}, ensure_ascii=False, indent=2) + "\n", "utf-8")


def verify(archive: Path, commit: str, version: str) -> int:
    with zipfile.ZipFile(archive) as package:
        files: dict[str, zipfile.ZipInfo] = {}
        seen: set[str] = set()
        infos = package.infolist()
        if len(infos) > MAX_ARCHIVE_ENTRIES:
            raise ValueError(
                f"Release ZIP contains too many entries: {len(infos)} "
                f"(limit {MAX_ARCHIVE_ENTRIES})"
            )
        total_uncompressed = 0
        for entry in infos:
            name = entry.filename
            if entry.file_size < 0 or entry.compress_size < 0:
                raise ValueError(f"Release ZIP has invalid size metadata: {name}")
            if entry.file_size > MAX_ENTRY_UNCOMPRESSED_BYTES:
                raise ValueError(f"Release ZIP entry exceeds the uncompressed-size limit: {name}")
            total_uncompressed += entry.file_size
            if total_uncompressed > MAX_TOTAL_UNCOMPRESSED_BYTES:
                raise ValueError("Release ZIP exceeds the total uncompressed-size limit")
            if not entry.is_dir() and entry.file_size >= MIN_RATIO_CHECK_BYTES:
                if entry.compress_size == 0:
                    raise ValueError(f"Release ZIP entry has an impossible compression size: {name}")
                ratio = entry.file_size / entry.compress_size
                if ratio > MAX_ENTRY_COMPRESSION_RATIO:
                    raise ValueError(f"Release ZIP entry exceeds the compression-ratio limit: {name}")
            path = PurePosixPath(name)
            if (not name.startswith(PREFIX) or "\\" in name or ":" in name
                    or path.is_absolute() or ".." in path.parts):
                raise ValueError(f"Unsafe package entry: {name}")
            key = name.rstrip("/").casefold()
            if key in seen:
                raise ValueError(f"Duplicate package entry: {name}")
            seen.add(key)
            relative = name[len(PREFIX):]
            if relative.split("/", 1)[0] in {".git", ".runtime"}:
                raise ValueError("Private Git/runtime data must not be packaged")
            if not entry.is_dir():
                files[relative] = entry

        if not REQUIRED.union(GENERATED, {"SHA256SUMS.txt"}).issubset(files):
            raise ValueError("The source installer is missing required entries")
        for vendor in VENDORS:
            if not any(name.startswith(f"vendor/{vendor}/") for name in files):
                raise ValueError(f"Missing vendored source: {vendor}")

        manifest = json.loads(package.read(files["RELEASE-MANIFEST.json"]).decode("utf-8-sig"))
        if (not re.fullmatch(r"[0-9a-f]{40}", commit) or manifest.get("commit") != commit
                or manifest.get("version") != version or manifest.get("sourceMode") != "Vendor"
                or manifest.get("target") != "Windows x64"):
            raise ValueError("Release manifest does not match the selected commit/version")

        ledger = {}
        for line in package.read(files["SHA256SUMS.txt"]).decode("utf-8").splitlines():
            expected, separator, name = line.partition("  ")
            if (not separator or not re.fullmatch(r"[0-9a-f]{64}", expected)
                    or name not in files or name in ledger or name in GENERATED
                    or name == "SHA256SUMS.txt"):
                raise ValueError("Invalid, duplicate or missing release ledger entry")
            ledger[name] = expected
        if set(files) != set(ledger).union(GENERATED, {"SHA256SUMS.txt"}):
            raise ValueError("ZIP file list differs from the committed release ledger")
        for name, expected in ledger.items():
            with package.open(files[name]) as stream:
                actual = hashlib.file_digest(stream, "sha256").hexdigest()
            if actual != expected:
                raise ValueError(f"Package checksum mismatch: {name}")
        index = json.loads(package.read(files["RELEASE-GIT-INDEX.json"]).decode("utf-8"))
        entries = index.get("files", {})
        if index.get("schemaVersion") != 1 or index.get("commit") != commit or set(entries) != set(ledger) | {"SHA256SUMS.txt"}:
            raise ValueError("Release Git index differs from the immutable commit file list")
        links = set()
        for name, record in entries.items():
            if not isinstance(record, dict) or record.get("mode") not in {"100644", "100755", "120000"} or not re.fullmatch(r"[0-9a-f]{40}", record.get("blob", "")):
                raise ValueError("Release Git index contains an invalid mode/blob")
            payload = package.read(files[name])
            if hashlib.sha1(b"blob " + str(len(payload)).encode() + b"\0" + payload).hexdigest() != record["blob"]:
                raise ValueError("Release Git index blob does not match packaged source")
            zipped_mode = files[name].external_attr >> 16
            if stat.S_ISLNK(zipped_mode) and record["mode"] != "120000":
                raise ValueError("ZIP link mode does not match the release Git index")
            if record["mode"] == "120000":
                target = payload.decode("utf-8")
                resolved = posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
                if (not target or target.startswith("/") or "\\" in target or ":" in target or "\0" in target
                        or resolved in {"..", "."} or resolved.startswith("../")):
                    raise ValueError("Release source link escapes the package")
                links.add(name)
        for name in entries:
            if any(parent.as_posix() in links for parent in PurePosixPath(name).parents):
                raise ValueError("Release source traverses a packaged link")
        return len(ledger)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, nargs="?")
    parser.add_argument("--commit", required=True)
    parser.add_argument("--version")
    parser.add_argument("--write-index", type=Path)
    parser.add_argument("--repository", type=Path)
    args = parser.parse_args()
    try:
        if args.write_index:
            if not args.repository:
                raise ValueError("Writing the immutable index requires a repository")
            export_index(args.repository, args.commit, args.write_index)
            print("Exported immutable release file modes and Git blobs")
            return 0
        if not args.archive or not args.version:
            raise ValueError("Archive verification requires an archive and version")
        count = verify(args.archive, args.commit, args.version)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        parser.exit(1, str(error) + "\n")
    print(f"Verified installer ZIP: {count} committed resource checksums, commit {args.commit}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
