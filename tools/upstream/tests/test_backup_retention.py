from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backup_retention as retention


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class BackupRetentionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.anchor, self.home = self.base / "suite", self.base / "home"
        self.home.mkdir()
        self.install(self.anchor)
        self.program = self.home / "program-generations/legacy/desktop/main.cjs"
        write(self.program, b"retained program")

    def install(self, root):
        record = {"schemaVersion": 1, "root": str(root), "qpetHome": str(self.home), "sourceMode": "Vendor"}
        if root != self.anchor:
            record["localUpdateRoot"] = str(self.anchor)
            write(root / "state/local-upstream-owner.json", {"schemaVersion": 1,
                "anchorRoot": str(self.anchor), "generation": root.parent.name})
        write(root / "state/install.json", record)
        write(root / "state/owner.json", {"schemaVersion": 1, "application": "Q-PET Suite"})

    def job(self, number):
        return self.anchor / "updates" / f"{number:032x}"

    def backup(self, number, content=b"same private bytes", old_root=None):
        directory = self.job(number)
        inventory = {"suite": {}, "qpet": {}, "llbot": {}}
        for group, name in (("suite", "config/suite.json"), ("qpet", "social/memory.db"), ("llbot", "data/account.bin")):
            file = directory / "backup" / group / name
            write(file, content)
            inventory[group][name] = {"sha256": checksum(file), "bytes": len(content)}
        write(directory / "backup/inventory.json", inventory)
        stamp = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=30, seconds=-number)
        receipt = {"schemaVersion": 1, "jobId": directory.name, "status": "completed",
            "anchorRoot": str(self.anchor), "qpetHome": str(self.home),
            "oldRoot": str(old_root or self.anchor), "completedAt": stamp.isoformat(),
            "inventorySha256": checksum(directory / "backup/inventory.json")}
        write(directory / "completion.json", receipt)
        for name in ("suite/retained.bin", "qpet-program/retained.bin", "logs/private.log", "source/source.py"):
            write(directory / name, b"never remove siblings")
        return directory / "backup"

    def baseline(self, count=5):
        updates = self.anchor / "updates"
        if updates.exists():
            shutil.rmtree(updates)
        for number in range(1, count + 1):
            self.backup(number)

    def change_receipt(self, number, **values):
        file = self.job(number) / "completion.json"
        record = json.loads(file.read_text())
        record.update(values)
        write(file, record)

    def reseal_inventory(self, number, inventory):
        file = self.job(number) / "backup/inventory.json"
        write(file, inventory)
        self.change_receipt(number, inventorySha256=checksum(file))

    def test_default_keeps_three_and_removes_only_redundant_backup_children(self):
        self.baseline()
        result = retention.retain_backups(self.anchor, self.home)
        self.assertEqual(result, {"backupRetention": 3, "backupsRetained": 3,
            "backupsRemoved": 2, "retentionProtected": False})
        for number in range(1, 6):
            directory = self.job(number)
            self.assertEqual((directory / "backup").exists(), number >= 3)
            for name in ("completion.json", "suite/retained.bin", "qpet-program/retained.bin", "logs/private.log", "source/source.py"):
                self.assertTrue((directory / name).is_file())
        self.assertEqual(self.program.read_bytes(), b"retained program")

    def test_unique_old_snapshot_is_preserved_even_if_current_home_has_same_bytes(self):
        self.baseline()
        self.backup(1, b"only old snapshot")
        write(self.home / "social/memory.db", b"only old snapshot")
        result = retention.retain_backups(self.anchor, self.home)
        self.assertTrue((self.job(1) / "backup").is_dir())
        self.assertFalse((self.job(2) / "backup").exists())
        self.assertEqual(result["backupsRetained"], 4)
        self.assertTrue(result["retentionProtected"])

    def test_receipt_must_bind_exact_completed_job_and_installation(self):
        cases = [{"schemaVersion": True}, {"jobId": "f" * 32}, {"status": "failed"},
            {"status": "rolled_back"}, {"anchorRoot": str(self.base)}, {"qpetHome": str(self.base)},
            {"oldRoot": str(self.base)}, {"inventorySha256": "0" * 64},
            {"completedAt": "2026-01-01T00:00:00"}, {"completedAt": "not a date"}]
        for changes in cases:
            with self.subTest(changes=changes):
                self.baseline()
                self.change_receipt(1, **changes)
                result = retention.retain_backups(self.anchor, self.home)
                self.assertTrue((self.job(1) / "backup").is_dir())
                self.assertTrue(result["retentionProtected"])

    def test_missing_receipt_and_unrecognized_directories_are_not_pruned(self):
        self.baseline()
        (self.job(1) / "completion.json").unlink()
        unknown = self.anchor / "updates/manual-backup/backup/private.bin"
        write(unknown, b"unrecognized")
        result = retention.retain_backups(self.anchor, self.home)
        self.assertTrue((self.job(1) / "backup").is_dir())
        self.assertEqual(unknown.read_bytes(), b"unrecognized")
        self.assertTrue(result["retentionProtected"])

    def test_modified_backup_bytes_are_preserved_and_cannot_supply_evidence(self):
        self.baseline()
        file = self.job(1) / "backup/qpet/social/memory.db"
        write(file, b"changed private data")
        result = retention.retain_backups(self.anchor, self.home)
        self.assertEqual(file.read_bytes(), b"changed private data")
        self.assertTrue(result["retentionProtected"])
        self.baseline()
        for number in (3, 4, 5):
            write(self.job(number) / "backup/qpet/social/memory.db", b"changed keeper")
        result = retention.retain_backups(self.anchor, self.home)
        self.assertEqual(result["backupsRemoved"], 0)
        self.assertTrue(all((self.job(number) / "backup").is_dir() for number in range(1, 6)))

    def test_unknown_file_or_empty_directory_protects_entire_backup(self):
        for directory in (False, True):
            with self.subTest(directory=directory):
                self.baseline()
                extra = self.job(1) / "backup/unknown"
                if directory:
                    extra.mkdir()
                else:
                    write(extra, b"unique private data")
                result = retention.retain_backups(self.anchor, self.home)
                self.assertTrue(extra.exists())
                self.assertTrue((self.job(1) / "backup/qpet/social/memory.db").is_file())
                self.assertTrue(result["retentionProtected"])

    def test_inventory_paths_types_and_groups_are_strict(self):
        mutations = ("../outside", "/outside", "C:/outside", "a\\b", "a:b", "a/../b", "a./b", "a /b", "CON.txt", "a\x00b")
        for name in mutations:
            with self.subTest(path=name):
                self.baseline()
                inventory = json.loads((self.job(1) / "backup/inventory.json").read_text())
                inventory["qpet"][name] = {"sha256": "a" * 64, "bytes": 0}
                self.reseal_inventory(1, inventory)
                self.assertTrue(retention.retain_backups(self.anchor, self.home)["retentionProtected"])
                self.assertTrue((self.job(1) / "backup").is_dir())
        for mutation in ("bool-size", "hash", "extra-field", "case-alias", "future-data"):
            with self.subTest(mutation=mutation):
                self.baseline()
                inventory = json.loads((self.job(1) / "backup/inventory.json").read_text())
                entry = inventory["qpet"]["social/memory.db"]
                if mutation == "bool-size": entry["bytes"] = True
                elif mutation == "hash": entry["sha256"] = "not a hash"
                elif mutation == "extra-field": entry["unverified"] = True
                elif mutation == "case-alias": inventory["qpet"]["SOCIAL/memory.db"] = entry
                else: inventory["data"] = {}
                self.reseal_inventory(1, inventory)
                self.assertTrue(retention.retain_backups(self.anchor, self.home)["retentionProtected"])
                self.assertTrue((self.job(1) / "backup").is_dir())

    def test_generation_owner_is_required_and_retained(self):
        self.baseline()
        previous = self.job(99) / "suite"
        self.install(previous)
        self.change_receipt(1, oldRoot=str(previous))
        result = retention.retain_backups(self.anchor, self.home)
        self.assertEqual(result["backupsRemoved"], 2)
        self.assertTrue((previous / "state/install.json").is_file())
        self.baseline()
        self.install(previous)
        self.change_receipt(1, oldRoot=str(previous))
        write(previous / "state/local-upstream-owner.json", {"schemaVersion": 1,
            "anchorRoot": str(self.anchor), "generation": "f" * 32})
        self.assertTrue(retention.retain_backups(self.anchor, self.home)["retentionProtected"])
        self.assertTrue((self.job(1) / "backup").is_dir())

    def test_symlinks_are_never_followed_or_removed(self):
        self.baseline()
        outside = self.base / "outside.bin"
        write(outside, b"outside private data")
        target = self.job(1) / "backup/qpet/social/memory.db"
        target.unlink()
        try:
            target.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("Symbolic links unavailable on this runner")
        result = retention.retain_backups(self.anchor, self.home)
        self.assertTrue(target.is_symlink())
        self.assertEqual(outside.read_bytes(), b"outside private data")
        self.assertTrue(result["retentionProtected"])

    def test_duplicate_json_members_are_rejected(self):
        self.baseline()
        receipt = self.job(1) / "completion.json"
        receipt.write_text(receipt.read_text().replace('"status": "completed"', '"status": "failed", "status": "completed"'))
        self.assertTrue(retention.retain_backups(self.anchor, self.home)["retentionProtected"])
        self.assertTrue((self.job(1) / "backup").is_dir())

    def test_retention_count_and_installation_errors_never_delete(self):
        self.baseline()
        for count in (True, 0, -1, 101, 3.0):
            with self.subTest(count=count), self.assertRaises(ValueError):
                retention.retain_backups(self.anchor, self.home, count)
        write(self.anchor / "state/owner.json", {"application": "some other program"})
        with self.assertRaises(ValueError):
            retention.retain_backups(self.anchor, self.home)
        self.assertTrue(all((self.job(number) / "backup").is_dir() for number in range(1, 6)))

    def test_missing_updates_is_a_read_only_noop(self):
        result = retention.retain_backups(self.anchor, self.home)
        self.assertEqual(result["backupsRemoved"], 0)
        self.assertEqual(result["backupsRetained"], 0)
        self.assertFalse((self.anchor / "updates").exists())

    def test_hash_compares_change_times_within_the_same_stat_api(self):
        # Windows stat(path) may report creation time while fstat reports
        # metadata change time. Distinct, stable values are not a mutation.
        file = self.home / "private.bin"
        write(file, b"unchanged private bytes")
        by_path = file.stat()
        by_handle = SimpleNamespace(**{name: getattr(by_path, name) for name in
            ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")})
        by_handle.st_ctime_ns += 100_000
        with patch.object(retention.os, "fstat", return_value=by_handle):
            self.assertEqual(retention._hash(file), checksum(file))

    def test_hash_rejects_handle_or_path_change_time_mutation(self):
        file = self.home / "private.bin"
        write(file, b"unchanged private bytes")
        original = file.stat()
        def evidence(change):
            value = SimpleNamespace(**{name: getattr(original, name) for name in
                ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")})
            value.st_ctime_ns += change
            return value
        with self.subTest(api="handle"), patch.object(retention, "_file", return_value=original), \
                patch.object(retention.os, "fstat", side_effect=[evidence(100_000), evidence(100_001)]):
            with self.assertRaisesRegex(retention.RetentionError, "changed while reading"):
                retention._hash(file)
        with self.subTest(api="path"), patch.object(retention, "_file", side_effect=[original, evidence(1)]), \
                patch.object(retention.os, "fstat", return_value=evidence(100_000)):
            with self.assertRaisesRegex(retention.RetentionError, "changed while reading"):
                retention._hash(file)

    def test_backup_changed_after_inventory_scan_is_not_deleted(self):
        self.baseline(4)
        original = retention._remove_backup
        file = self.job(1) / "backup/qpet/social/memory.db"
        def change_before_remove(candidate, kept):
            write(file, b"changed after initial scan")
            return original(candidate, kept)
        with patch.object(retention, "_remove_backup", side_effect=change_before_remove):
            result = retention.retain_backups(self.anchor, self.home)
        self.assertEqual(file.read_bytes(), b"changed after initial scan")
        self.assertEqual(result["backupsRemoved"], 0)
        self.assertTrue((self.job(1) / "backup/inventory.json").is_file())

    def test_retained_copy_changed_after_inventory_scan_blocks_old_backup_deletion(self):
        self.baseline(4)
        original = retention._remove_backup
        def change_keeper(candidate, kept):
            write(kept[0].root / "qpet/social/memory.db", b"changed retained copy")
            return original(candidate, kept)
        with patch.object(retention, "_remove_backup", side_effect=change_keeper):
            result = retention.retain_backups(self.anchor, self.home)
        self.assertEqual((self.job(1) / "backup/qpet/social/memory.db").read_bytes(), b"same private bytes")
        self.assertTrue((self.job(1) / "backup/inventory.json").is_file())
        self.assertEqual(result["backupsRemoved"], 0)
        self.assertTrue(result["retentionProtected"])

    def test_new_file_during_removal_is_never_recursively_deleted(self):
        self.baseline(4)
        file = self.job(1) / "backup/new-private-file.bin"
        original = Path.unlink
        inserted = False
        def insert_while_removing(path, *args, **kwargs):
            nonlocal inserted
            if not inserted and path.is_relative_to(self.job(1) / "backup"):
                inserted = True
                write(file, b"concurrent unique bytes")
            return original(path, *args, **kwargs)
        with patch.object(Path, "unlink", insert_while_removing):
            result = retention.retain_backups(self.anchor, self.home)
        self.assertEqual(file.read_bytes(), b"concurrent unique bytes")
        self.assertTrue((self.job(1) / "backup").is_dir())
        self.assertEqual(result["backupsRemoved"], 0)
        self.assertTrue(result["retentionProtected"])


if __name__ == "__main__":
    unittest.main()
