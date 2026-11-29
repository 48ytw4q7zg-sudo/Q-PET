"""Extract a verified upstream tarball without links or path traversal."""
from __future__ import annotations

import argparse
from pathlib import Path, PurePosixPath
import tarfile


def extract(archive: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    with tarfile.open(archive, "r:gz") as source:
        members = source.getmembers()
        for member in members:
            name = PurePosixPath(member.name.replace("\\", "/"))
            if name.is_absolute() or ".." in name.parts or ":" in str(name):
                raise ValueError("Unsafe archive member path")
            if not (member.isfile() or member.isdir()):
                raise ValueError("Archive links and special files are not allowed")
            target = (root / str(name)).resolve()
            if not target.is_relative_to(root):
                raise ValueError("Archive member escapes the extraction directory")
        # All members were checked before creating any member. Python's data filter
        # provides a second boundary and rejects platform-specific special entries.
        source.extractall(root, members=members, filter="data")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    extract(args.archive, args.destination)


if __name__ == "__main__":
    main()
