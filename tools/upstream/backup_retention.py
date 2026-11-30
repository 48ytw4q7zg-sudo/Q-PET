"""Conservatively retire redundant personal-data backup copies.

The caller must hold the existing per-home update/lifecycle locks. Only after a
transaction has reached its verified completion point, atomically write:

    <anchor>/updates/<jobId>/completion.json = {
        "schemaVersion": 1, "jobId": "<32 lowercase hex digits>",
        "status": "completed", "anchorRoot": "<absolute anchor>",
        "qpetHome": "<absolute home>", "oldRoot": "<owned prior generation>",
        "completedAt": "<timezone-aware completion timestamp>",
        "inventorySha256": "<SHA-256 of backup/inventory.json bytes>"
    }

Do not issue receipts for previews, failed updates, rollbacks or incomplete
backups. Receipt creation and retention failure must not undo a healthy update.
Legacy backups without this exact receipt remain untouched.

At least the newest ``keep`` verified backups survive. An older backup is
eligible only when every recorded byte has a matching copy in those retained
backups. Mutable live data and program generations are never redundancy proof.
Unknown, changed, interrupted or unique backups remain, so keep is not a cap.
This helper neither restores data nor deletes generations/program archives.
External-data inventory extensions are deliberately protected until supported
by the transaction's data identity and program leases.
"""
from __future__ import annotations

from dataclasses import dataclass
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import stat

JOB = re.compile(r"[a-f0-9]{32}\Z")
HASH = re.compile(r"[a-f0-9]{64}\Z")
MAX_FILES = 100_000
RECEIPT_KEYS = {"schemaVersion", "jobId", "status", "anchorRoot", "qpetHome", "oldRoot", "completedAt", "inventorySha256"}


class RetentionError(ValueError):
    """Unverified evidence is a reason to keep a backup, never to delete it."""


def _plain(path: Path) -> Path:
    path = Path(path)
    if not path.is_absolute() or path != Path(os.path.abspath(path)):
        raise RetentionError("Expected an absolute normalized installation path.")
    for parent in (path, *path.parents):
        try:
            value = parent.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(value.st_mode) or getattr(value, "st_file_attributes", 0) & 0x400:
            raise RetentionError("Linked backup paths are not supported.")
    return path


def _file(path: Path):
    value = _plain(path).stat()
    if not stat.S_ISREG(value.st_mode):
        raise RetentionError("Expected a regular backup file.")
    return value


def _identity(value):
    return value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns


def _hash(path: Path) -> str:
    before = _file(path)
    with path.open("rb") as handle:
        opened = os.fstat(handle.fileno())
        # Windows path stat and fstat can give ctime different meanings
        # (creation versus change time; CPython issue 157671). Compare file
        # identity across APIs, but retain both full before/after checks.
        if _identity(before)[:4] != _identity(opened)[:4]:
            raise RetentionError("Backup changed while opening it.")
        result = hashlib.file_digest(handle, "sha256").hexdigest()
        after = os.fstat(handle.fileno())
    if _identity(opened) != _identity(after) or _identity(before) != _identity(_file(path)):
        raise RetentionError("Backup changed while reading it.")
    return result


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise RetentionError("Duplicate evidence fields are not supported.")
        result[key] = value
    return result


def _read(path: Path, maximum: int = 64 * 1024) -> dict:
    if _file(path).st_size > maximum:
        raise RetentionError("Backup evidence is oversized.")
    value = json.loads(path.read_text("utf-8-sig"), object_pairs_hook=_object)
    if not isinstance(value, dict):
        raise RetentionError("Expected a backup evidence object.")
    return value


def _installed(root: Path, home: Path) -> dict:
    record, owner = _read(root / "state/install.json", 2 * 1024 * 1024), _read(root / "state/owner.json")
    if (type(record.get("schemaVersion")) is not int or record["schemaVersion"] != 1
            or record.get("sourceMode") != "Vendor" or record.get("root") != str(root)
            or record.get("qpetHome") != str(home) or type(owner.get("schemaVersion")) is not int
            or owner["schemaVersion"] != 1 or owner.get("application") != "Q-PET Suite"
            or os.path.lexists(root / "state/relocation-pending.json")):
        raise RetentionError("Backup installation ownership is unverified.")
    return record


def _generation(anchor: Path, home: Path, value) -> None:
    if not isinstance(value, str):
        raise RetentionError("Missing previous generation.")
    root = _plain(Path(value))
    record = _installed(root, home)
    if root == anchor:
        return
    generation = root.parent.name
    if not JOB.fullmatch(generation) or root != anchor / "updates" / generation / "suite":
        raise RetentionError("Previous generation is outside the owned installation.")
    owner = _read(root / "state/local-upstream-owner.json")
    if (record.get("localUpdateRoot") != str(anchor) or type(owner.get("schemaVersion")) is not int
            or owner["schemaVersion"] != 1 or owner.get("anchorRoot") != str(anchor) or owner.get("generation") != generation):
        raise RetentionError("Previous generation ownership is unverified.")


def _name(value) -> str:
    if (not isinstance(value, str) or not 1 <= len(value) <= 1024
            or any(ord(char) < 32 or char in '<>:"\\|?*' for char in value)):
        raise RetentionError("Unsafe inventory path.")
    for part in value.split("/"):
        reserved = part.split(".", 1)[0].upper()
        if (not part or part in {".", ".."} or len(part) > 255 or part.endswith((" ", "."))
                or reserved in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}):
            raise RetentionError("Unsafe inventory path.")
    return value


def _entries(inventory: dict) -> tuple[dict, frozenset[str]]:
    if set(inventory) != {"suite", "qpet", "llbot"}:
        raise RetentionError("Unsupported backup inventory groups.")
    entries, directories, aliases = {}, set(), {}
    for group, values in inventory.items():
        if not isinstance(values, dict):
            raise RetentionError("Invalid backup inventory group.")
        for relative, identity in values.items():
            name = group + "/" + _name(relative)
            if (not isinstance(identity, dict) or set(identity) != {"sha256", "bytes"}
                    or not isinstance(identity["sha256"], str) or not HASH.fullmatch(identity["sha256"])
                    or type(identity["bytes"]) is not int or not 0 <= identity["bytes"] <= 2**63 - 1):
                raise RetentionError("Invalid backup file identity.")
            parts = name.split("/")
            for length in range(1, len(parts) + 1):
                prefix = "/".join(parts[:length])
                folded = prefix.casefold()
                if folded in aliases and aliases[folded] != prefix:
                    raise RetentionError("Ambiguous case in backup paths.")
                aliases[folded] = prefix
                if length < len(parts):
                    directories.add(prefix)
            entries[name] = identity
            if len(entries) > MAX_FILES:
                raise RetentionError("Backup inventory is too large.")
    return entries, frozenset(directories)


def _scan(root: Path) -> tuple[set[str], set[str]]:
    if not stat.S_ISDIR(_plain(root).stat().st_mode):
        raise RetentionError("Expected a backup directory.")
    files, directories, pending = set(), set(), [root]
    while pending:
        for path in pending.pop().iterdir():
            value = _plain(path).lstat()
            relative = _name(path.relative_to(root).as_posix())
            if stat.S_ISDIR(value.st_mode):
                directories.add(relative)
                pending.append(path)
            elif stat.S_ISREG(value.st_mode):
                files.add(relative)
            else:
                raise RetentionError("Special files cannot be pruned.")
            if len(files) + len(directories) > MAX_FILES * 10:
                raise RetentionError("Backup tree is too large.")
    return files, directories


def _matches(path: Path, identity: dict) -> bool:
    return _file(path).st_size == identity["bytes"] and _hash(path) == identity["sha256"]


@dataclass(frozen=True)
class _Backup:
    directory: Path
    anchor: Path
    home: Path
    receipt: dict
    entries: dict
    directories: frozenset[str]
    stamp: dt.datetime

    @property
    def root(self):
        return self.directory / "backup"


def _snapshot(directory: Path, anchor: Path, home: Path) -> _Backup:
    _installed(anchor, home)
    receipt = _read(directory / "completion.json")
    if (set(receipt) != RECEIPT_KEYS or type(receipt.get("schemaVersion")) is not int
            or receipt["schemaVersion"] != 1 or receipt["jobId"] != directory.name or receipt["status"] != "completed"
            or receipt["anchorRoot"] != str(anchor) or receipt["qpetHome"] != str(home)
            or not isinstance(receipt["inventorySha256"], str) or not HASH.fullmatch(receipt["inventorySha256"])
            or not isinstance(receipt["completedAt"], str) or len(receipt["completedAt"]) > 64):
        raise RetentionError("Completion receipt does not bind this backup.")
    stamp = dt.datetime.fromisoformat(receipt["completedAt"].replace("Z", "+00:00"))
    if stamp.tzinfo is None or stamp > dt.datetime.now(dt.timezone.utc):
        raise RetentionError("Invalid backup completion timestamp.")
    _generation(anchor, home, receipt["oldRoot"])
    root = directory / "backup"
    ledger = root / "inventory.json"
    if _hash(ledger) != receipt["inventorySha256"]:
        raise RetentionError("Backup inventory changed.")
    entries, directories = _entries(_read(ledger, 32 * 1024 * 1024))
    files, actual_directories = _scan(root)
    if files != set(entries) | {"inventory.json"} or actual_directories != directories:
        raise RetentionError("Backup contains missing or unrecorded content.")
    if any(not _matches(root / name, identity) for name, identity in entries.items()):
        raise RetentionError("Backup file bytes changed.")
    if _hash(ledger) != receipt["inventorySha256"] or _read(directory / "completion.json") != receipt:
        raise RetentionError("Backup evidence changed during verification.")
    return _Backup(directory, anchor, home, receipt, entries, directories, stamp)


def _remove_backup(candidate: _Backup, kept: list[_Backup]) -> None:
    # Revalidate after discovery: neither a changed backup nor a changed keeper
    # may authorize deletion. All old files need evidence before any removal.
    fresh = _snapshot(candidate.directory, candidate.anchor, candidate.home)
    if fresh != candidate:
        raise RetentionError("Backup changed after discovery.")
    verified = [_snapshot(other.directory, other.anchor, other.home) for other in kept]
    if verified != kept:
        raise RetentionError("Retained backup changed after discovery.")
    copies = {}
    for name, identity in candidate.entries.items():
        copy = next((other.root / name for other in verified if other.entries.get(name) == identity), None)
        if copy is None:
            raise RetentionError("Backup still contains unique bytes.")
        copies[name] = copy
    for name, identity in candidate.entries.items():
        original = candidate.root / name
        if not _matches(original, identity) or not _matches(copies[name], identity):
            raise RetentionError("Backup bytes changed before deletion.")
        _plain(original).unlink()
    # Never use rmtree: a concurrently added unlisted file or directory must
    # survive. rmdir refuses nonempty paths; incomplete cleanup stays protected.
    for name in sorted(candidate.directories, key=lambda name: (-name.count("/"), name)):
        _plain(candidate.root / name).rmdir()
    ledger = candidate.root / "inventory.json"
    if set(candidate.root.iterdir()) != {ledger} or _hash(ledger) != candidate.receipt["inventorySha256"]:
        raise RetentionError("Backup contents changed during cleanup.")
    _plain(ledger).unlink()
    _plain(candidate.root).rmdir()


def retain_backups(anchor: Path, home: Path, keep: int = 3) -> dict:
    """Prune redundant completed backup children under caller-held update locks.

    Returns public counts only; no personal paths, file names or contents. An
    invalid installation/count raises ValueError/OSError before deletion. An invalid or
    unique individual backup is retained and sets retentionProtected instead.
    """
    if type(keep) is not int or not 1 <= keep <= 100:
        raise ValueError("Backup retention must be an integer between 1 and 100.")
    anchor, home = _plain(anchor), _plain(home)
    if (anchor == Path(anchor.anchor) or home == Path(home.anchor) or anchor == home
            or home.is_relative_to(anchor / "updates") or not home.is_dir()):
        raise RetentionError("Invalid installation or personal home.")
    _installed(anchor, home)
    updates = _plain(anchor / "updates")
    candidates, protected, found, removed = [], False, 0, 0
    for directory in sorted(updates.iterdir()) if updates.exists() else []:
        if not JOB.fullmatch(directory.name) or not os.path.lexists(directory / "backup"):
            continue
        found += 1
        try:
            candidates.append(_snapshot(directory, anchor, home))
        except (OSError, ValueError, KeyError, TypeError):
            protected = True
    candidates.sort(key=lambda item: (item.stamp, item.directory.name), reverse=True)
    kept = candidates[:keep]
    for candidate in candidates[keep:]:
        try:
            _remove_backup(candidate, kept)
            removed += 1
        except (OSError, ValueError, KeyError, TypeError):
            protected = True
    return {"backupRetention": keep, "backupsRetained": found - removed,
        "backupsRemoved": removed, "retentionProtected": protected}
