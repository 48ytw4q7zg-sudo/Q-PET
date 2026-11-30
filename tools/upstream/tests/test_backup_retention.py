from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import local_update as local


def write(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())


def checksum(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class BackupRetentionRaceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.anchor, self.home = self.base / "suite", self.base / "home"
        self.home.mkdir()
        self.install(self.anchor)

    def install(self, root):
        core = root / "apps/llbot/version/bin/llbot"
        write(core / "llbot.js", b"retained program")
        record = {"schemaVersion": 1, "root": str(root), "qpetHome": str(self.home),
            "sourceMode": "Vendor", "paths": {"llbot": str(core / "llbot.js")}}
        if root != self.anchor:
            record["localUpdateRoot"] = str(self.anchor)
            write(root / "state/local-upstream-owner.json", {"schemaVersion": 1,
                "anchorRoot": str(self.anchor), "generation": root.parent.name})
        write(root / "state/install.json", record)
        write(root / "state/owner.json", {"schemaVersion": 1, "application": "Q-PET Suite"})

    def job(self, number):
        return self.anchor / "updates" / f"{number:032x}"

    def backup(self, number, *, old_root=None, external=None):
        directory = self.job(number)
        inventory = {"suite": {}, "qpet": {}, "llbot": {}}
        members = [("suite", "config/suite.json"), ("qpet", "social/memory.db"), ("llbot", "data/account.bin")]
        if external is not None:
            inventory["data"] = {}
            members.append(("data", "memory/private.bin"))
        for group, name in members:
            path = directory / "backup" / group / name
            write(path, b"same private bytes")
            inventory[group][name] = {"sha256": checksum(path), "bytes": path.stat().st_size}
        write(directory / "backup/inventory.json", inventory)
        stamp = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=30, seconds=-number)
        receipt = {"schemaVersion": 1, "jobId": directory.name, "status": "completed",
            "qpetHome": str(self.home), "oldRoot": str(old_root or self.anchor), "retainedAt": stamp.isoformat(),
            "inventorySha256": checksum(directory / "backup/inventory.json")}
        if external is not None:
            receipt["dataRoot"] = str(external)
        write(directory / "completion.json", receipt)
        write(directory / "suite/program.bin", b"never delete a retained generation")
        write(directory / "source/source.py", b"never delete a source checkout")
        return directory / "backup"

    def baseline(self, count=4, **kwargs):
        return [self.backup(number, **kwargs) for number in range(1, count + 1)]

    def inject_after_hash(self, target, mutation):
        original = hashlib.file_digest
        invoked = []
        def read_then_change(stream, algorithm, *args, **kwargs):
            value = original(stream, algorithm, *args, **kwargs)
            if not invoked and Path(stream.name) == target:
                invoked.append(True)
                mutation()
            return value
        return invoked, patch.object(hashlib, "file_digest", side_effect=read_then_change)

    def assert_protected(self, report, count=4):
        self.assertEqual(report["backupsRetained"], count)
        self.assertTrue(report["retentionProtected"])
        self.assertTrue((self.job(1) / "backup/inventory.json").is_file())
        self.assertTrue((self.job(1) / "suite/program.bin").is_file())

    def test_new_file_after_inventory_scan_is_preserved(self):
        old = self.baseline()[0]
        added = old / "qpet/new-private.bin"
        injected, during_hash = self.inject_after_hash(old / "suite/config/suite.json",
            lambda: write(added, b"unique bytes added after the inventory scan"))
        with during_hash:
            report = local.retain_backups(self.anchor, self.home)
        self.assertTrue(injected)
        self.assertEqual(added.read_bytes(), b"unique bytes added after the inventory scan")
        self.assert_protected(report)

    def test_recorded_file_changed_after_hash_is_preserved(self):
        old = self.baseline()[0]
        changed = old / "qpet/social/memory.db"
        injected, during_hash = self.inject_after_hash(changed,
            lambda: write(changed, b"the only revised private backup"))
        with during_hash:
            report = local.retain_backups(self.anchor, self.home)
        self.assertTrue(injected)
        self.assertEqual(changed.read_bytes(), b"the only revised private backup")
        self.assert_protected(report)

    def test_redundant_copies_changed_during_verification_cannot_authorize_delete(self):
        backups = self.baseline()
        def change_copies():
            for backup in backups[1:]:
                write(backup / "qpet/social/memory.db", b"newer private memory")
        injected, during_hash = self.inject_after_hash(backups[-1] / "qpet/social/memory.db", change_copies)
        with during_hash:
            report = local.retain_backups(self.anchor, self.home)
        self.assertTrue(injected)
        self.assertEqual((backups[0] / "qpet/social/memory.db").read_bytes(), b"same private bytes")
        self.assert_protected(report)

    def test_generation_owner_changed_after_discovery_protects_backup(self):
        previous = self.job(99) / "suite"
        self.install(previous)
        old = self.baseline(old_root=previous)[0]
        owner = previous / "state/local-upstream-owner.json"
        injected, during_hash = self.inject_after_hash(old / "suite/config/suite.json", lambda: write(owner,
            {"schemaVersion": 1, "anchorRoot": str(self.anchor), "generation": "f" * 32}))
        with during_hash:
            report = local.retain_backups(self.anchor, self.home)
        self.assertTrue(injected)
        self.assertEqual((old / "qpet/social/memory.db").read_bytes(), b"same private bytes")
        self.assertTrue((previous / "state/install.json").is_file())
        self.assert_protected(report)

    def test_new_file_during_removal_is_not_recursively_deleted(self):
        old = self.baseline()[0]
        added = old / "llbot/data/new-private.bin"
        unlink, injected = os.unlink, []
        def remove_with_new_file(path, *args, **kwargs):
            if not injected and Path(path).name == "suite.json":
                injected.append(True)
                write(added, b"unique bytes added while cleanup is running")
            return unlink(path, *args, **kwargs)
        with patch.object(os, "unlink", side_effect=remove_with_new_file):
            report = local.retain_backups(self.anchor, self.home)
        self.assertTrue(injected)
        self.assertEqual(added.read_bytes(), b"unique bytes added while cleanup is running")
        self.assert_protected(report)

    def test_recorded_file_changed_during_removal_is_preserved(self):
        old = self.baseline()[0]
        changed = old / "qpet/social/memory.db"
        unlink, injected = os.unlink, []
        def remove_with_changed_file(path, *args, **kwargs):
            if not injected and Path(path).name == "suite.json":
                injected.append(True)
                write(changed, b"unique revision written while cleanup is running")
            return unlink(path, *args, **kwargs)
        with patch.object(os, "unlink", side_effect=remove_with_changed_file):
            report = local.retain_backups(self.anchor, self.home)
        self.assertTrue(injected)
        self.assertEqual(changed.read_bytes(), b"unique revision written while cleanup is running")
        self.assert_protected(report)

    def test_unrecorded_empty_directory_protects_backup_before_removal(self):
        old = self.baseline()[0]
        added = old / "future-private-directory"
        added.mkdir()
        report = local.retain_backups(self.anchor, self.home)
        self.assertTrue(added.is_dir())
        self.assertEqual((old / "qpet/social/memory.db").read_bytes(), b"same private bytes")
        self.assert_protected(report)

    def test_external_data_retention_still_keeps_three_and_all_generations(self):
        external = self.base / "external-personal-data"
        write(external / "memory/private.bin", b"same private bytes")
        backups = self.baseline(5, external=external)
        report = local.retain_backups(self.anchor, self.home)
        self.assertEqual(report, {"backupRetention": 3, "backupsRetained": 3, "retentionProtected": False})
        self.assertEqual([backup.exists() for backup in backups], [False, False, True, True, True])
        self.assertEqual((external / "memory/private.bin").read_bytes(), b"same private bytes")
        for number in range(1, 6):
            self.assertEqual((self.job(number) / "suite/program.bin").read_bytes(), b"never delete a retained generation")
            self.assertTrue((self.job(number) / "source/source.py").is_file())

    def test_digest_allows_stable_windows_path_and_handle_ctime_difference(self):
        path = self.home / "private.bin"
        write(path, b"unchanged private bytes")
        before = path.stat()
        handle = SimpleNamespace(**{name: getattr(before, name) for name in
            ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")})
        handle.st_ctime_ns += 100_000
        with patch.object(local.os, "fstat", return_value=handle):
            self.assertEqual(local._backup_digest(path), checksum(path))

    def test_digest_still_rejects_same_api_path_or_handle_ctime_change(self):
        path = self.home / "private.bin"
        write(path, b"unchanged private bytes")
        original = path.stat()
        def evidence(change):
            value = SimpleNamespace(**{name: getattr(original, name) for name in
                ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")})
            value.st_ctime_ns += change
            return value
        with self.subTest(api="handle"), patch.object(local, "_backup_file", return_value=original), \
                patch.object(local.os, "fstat", side_effect=[evidence(100_000), evidence(100_001)]):
            with self.assertRaises(local.LocalFailure):
                local._backup_digest(path)
        with self.subTest(api="path"), patch.object(local, "_backup_file", side_effect=[original, evidence(1)]), \
                patch.object(local.os, "fstat", return_value=evidence(100_000)):
            with self.assertRaises(local.LocalFailure):
                local._backup_digest(path)


if __name__ == "__main__":
    unittest.main()
