"""Verify the release ledger, or regenerate it from the Git index.

Hash symbolic links as their target text, never the destination contents.
Windows/ZIP checkouts may materialize the same target text as a regular file.
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path, PurePosixPath
import subprocess

LEDGER = "SHA256SUMS.txt"


def digest(path: Path) -> str:
    if path.is_symlink():
        return hashlib.sha256(os.readlink(path).encode("utf-8")).hexdigest()
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tracked_paths(root: Path) -> list[str]:
    raw = subprocess.check_output(
        ["git", "-C", str(root), "ls-files", "--stage", "-z"]
    ).decode("utf-8")
    paths = []
    for entry in filter(None, raw.split("\0")):
        details, name = entry.split("\t", 1)
        mode, _oid, stage = details.split()
        if stage != "0":
            raise ValueError(f"Unresolved Git conflict: {name}")
        if mode not in ("100644", "100755", "120000"):
            raise ValueError(f"Release requires real files, not a Git link: {name}")
        if name != LEDGER:
            paths.append(name)
    return sorted(paths)


def read_ledger(path: Path) -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        expected, separator, name = line.partition("  ")
        if (not separator or len(expected) != 64
                or any(c not in "0123456789abcdef" for c in expected)
                or not name or name in entries or name == LEDGER
                or PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts
                or "\\" in name or ":" in name):
            raise ValueError("Invalid or duplicate release ledger entry")
        entries[name] = expected
    return entries


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    ledger = root / LEDGER
    # ZIP downloads have a release ledger but no Git index.
    has_git = (root / ".git").exists()
    try:
        if args.write:
            if not has_git:
                raise ValueError("--write requires a Git checkout")
            paths = tracked_paths(root)
            ledger.write_text("".join(f"{digest(root / name)}  {name}\n" for name in paths),
                              encoding="utf-8", newline="\n")
        else:
            expected = read_ledger(ledger)
            paths = sorted(expected)
            if has_git and tracked_paths(root) != paths:
                raise ValueError("Tracked file list differs from the release ledger")
            errors = []
            for name in paths:
                try:
                    actual = digest(root / name)
                except OSError:
                    errors.append(f"Missing or unreadable: {name}")
                    continue
                if actual != expected[name]:
                    errors.append(f"Checksum mismatch: {name}")
            if errors:
                raise ValueError("\n".join(errors[:30]) +
                                 (f"\n... {len(errors)} mismatches in total" if len(errors) > 30 else ""))
        print(f"{len(paths)} resource checksums verified")
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(str(error))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
