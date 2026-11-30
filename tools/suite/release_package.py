"""Verify the actual source installer ZIP before it can become a release asset."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import zipfile

PREFIX = "Q-PET-Suite/"
GENERATED = {"RELEASE-MANIFEST.json", "START-HERE.txt"}
VENDORS = ("llbot-core", "llbot-ntqq", "llbot-onebot11", "astrbot", "maibot", "maibot-onebot")
REQUIRED = {
    "Install-QPetSuite.cmd", "Start-QPetSuite.cmd", "INSTALL-WINDOWS.md",
    "panel/QPet.Panel.csproj", "tools/Install-QPetSuite.ps1", "tools/Start-QPetSuite.ps1",
    "tools/Stop-QPetSuite.ps1", "tools/suite/source_build.py", "deploy/components.lock.json",
}


def verify(archive: Path, commit: str, version: str) -> int:
    with zipfile.ZipFile(archive) as package:
        files: dict[str, zipfile.ZipInfo] = {}
        seen: set[str] = set()
        for entry in package.infolist():
            name = entry.filename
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
        return len(ledger)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    try:
        count = verify(args.archive, args.commit, args.version)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        parser.exit(1, str(error) + "\n")
    print(f"Verified installer ZIP: {count} committed resource checksums, commit {args.commit}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
