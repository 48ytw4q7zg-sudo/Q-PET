"""Stopped external data snapshots and conservative backup retention."""
import hashlib
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import test_local_update as fixture
import test_local_update_plan as plans

local, write = fixture.local, fixture.write


class PersonalBackupTests(unittest.TestCase):
    transaction = fixture.TransactionTests.transaction
    prepare = fixture.TransactionTests.prepare

    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("Q_PET_DATA_DIR", None)
        fixture.TransactionTests.setUp(self)

    def test_external_data_is_snapshotted_after_stop_and_never_replaced_on_rollback(self):
        data = self.base / "external-personal-data"
        settings = data / "social/settings.json"
        write(settings, {"future": [1, 2], "choice": "before exit"})
        write(data / "memory/chat.db", b"opaque external memory")
        stopped = {"future": [1, 2], "choice": "flushed during graceful exit"}
        stop = self.runtime.stop

        def flush(root):
            write(settings, stopped)
            stop(root)

        with patch.dict(os.environ, {"Q_PET_DATA_DIR": str(data)}), patch.object(self.runtime, "stop", side_effect=flush):
            transaction = self.transaction()
            transaction.execute(self.prepare)
        inventory = local.read(transaction.directory / "backup/inventory.json")
        self.assertEqual(set(inventory["data"]), {"social/settings.json", "memory/chat.db"})
        for name, identity in inventory["data"].items():
            self.assertEqual((transaction.directory / "backup/data" / name).read_bytes(), (data / name).read_bytes())
            self.assertEqual(identity["sha256"], hashlib.sha256((data / name).read_bytes()).hexdigest())
        self.assertEqual(local.read(settings), stopped)
        self.assertNotIn(str(data), json.dumps(transaction.report))
        write(data / "memory/after-update.bin", b"newer external history")
        with patch.dict(os.environ, {"Q_PET_DATA_DIR": str(data)}):
            self.transaction(2, rollback=True).execute()
        self.assertEqual((data / "memory/after-update.bin").read_bytes(), b"newer external history")
        self.assertEqual(local.read(settings), stopped)

    def test_invalid_external_directory_blocks_before_build_or_stop(self):
        for number, invalid in enumerate(("relative-data", str(self.anchor), str(self.base), str(self.base / "missing"),
                                         str(Path(self.base.anchor)), str(self.base) + "\n"), 1):
            with self.subTest(case=number), patch.dict(os.environ, {"Q_PET_DATA_DIR": invalid}):
                with self.assertRaisesRegex(local.LocalFailure, "external_data_unverified"):
                    self.transaction(number).execute(self.prepare)
        self.assertFalse(self.runtime.calls)

    def test_linked_external_directory_blocks_without_following_it(self):
        data = self.base / "external-data"
        write(data / "settings.json", {"future": "retained"})
        link = self.base / "linked-data"
        try:
            link.symlink_to(data, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Directory symlinks unavailable")
        with patch.dict(os.environ, {"Q_PET_DATA_DIR": str(link)}):
            with self.assertRaisesRegex(local.LocalFailure, "external_data_unverified"):
                self.transaction().execute(self.prepare)
        self.assertFalse(self.runtime.calls)
        self.assertEqual(local.read(data / "settings.json"), {"future": "retained"})

    def test_panel_data_inside_managed_program_directories_blocks_before_build(self):
        for number, name in enumerate(("desktop", ".desktop-program-old", ".desktop-program-next", "program-generations", "builds"), 1):
            data = self.home / name / "personal"
            write(data / "settings.json", {"future": "must remain at its current location"})
            with self.subTest(directory=name), patch.dict(os.environ, {"Q_PET_DATA_DIR": str(data)}):
                with self.assertRaisesRegex(local.LocalFailure, "external_data_unverified"):
                    self.transaction(number).execute(self.prepare)
            self.assertEqual(local.read(data / "settings.json"), {"future": "must remain at its current location"})
        self.assertFalse(self.runtime.calls)

    def test_nested_data_uses_existing_home_snapshot_without_duplicates(self):
        with patch.dict(os.environ, {"Q_PET_DATA_DIR": str(self.home / "social")}):
            transaction = self.transaction()
            transaction.execute(self.prepare)
        inventory = local.read(transaction.directory / "backup/inventory.json")
        self.assertNotIn("data", inventory)
        self.assertIn("social/settings.json", inventory["qpet"])

    def test_pending_recovery_cannot_silently_switch_external_data_identity(self):
        data, other = self.base / "first-data", self.base / "second-data"
        data.mkdir()
        other.mkdir()
        with patch.dict(os.environ, {"Q_PET_DATA_DIR": str(data)}):
            transaction = self.transaction()
            with patch.object(self.runtime, "panel", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    transaction.execute(self.prepare)
        self.runtime.calls.clear()
        with patch.dict(os.environ, {"Q_PET_DATA_DIR": str(other)}):
            with self.assertRaisesRegex(local.LocalFailure, "external_data_unverified"):
                transaction.recover("interrupted")
        self.assertFalse(self.runtime.calls)
        with patch.dict(os.environ, {"Q_PET_DATA_DIR": str(data)}):
            transaction.recover("interrupted")
        self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)

    def test_completed_updates_keep_three_redundant_backups_and_every_generation(self):
        transactions = []
        for number in range(1, 6):
            transaction = self.transaction(number)
            transaction.execute(self.prepare)
            transactions.append(transaction)
        self.assertEqual(sum((item.directory / "backup").exists() for item in transactions), 3)
        self.assertTrue(all(item.new.is_dir() and item.source.is_dir() for item in transactions))
        self.assertEqual(transactions[-1].report["backupRetention"], 3)
        self.assertEqual(transactions[-1].report["backupsRetained"], 3)
        self.assertFalse(transactions[-1].report["retentionProtected"])

    def test_only_remaining_personal_snapshot_is_protected(self):
        first = self.transaction()
        first.execute(self.prepare)
        write(self.home / "chat/history.jsonl", b"newer private history")
        for number in range(2, 6):
            latest = self.transaction(number)
            latest.execute(self.prepare)
        self.assertEqual((first.directory / "backup/qpet/chat/history.jsonl").read_bytes(), b"private chat history\n")
        self.assertEqual(latest.report["backupsRetained"], 4)
        self.assertTrue(latest.report["retentionProtected"])

    def test_unverified_and_manually_modified_backups_are_protected(self):
        pending = self.anchor / "updates" / ("f" * 32) / "backup"
        write(pending / "qpet/only-copy.bin", b"unique interrupted snapshot")
        first = self.transaction()
        first.execute(self.prepare)
        saved = first.directory / "backup/qpet/chat/history.jsonl"
        saved.write_bytes(b"manually annotated historical snapshot")
        for number in range(2, 5):
            latest = self.transaction(number)
            latest.execute(self.prepare)
        self.assertEqual(saved.read_bytes(), b"manually annotated historical snapshot")
        self.assertEqual((pending / "qpet/only-copy.bin").read_bytes(), b"unique interrupted snapshot")
        self.assertEqual(latest.report["status"], "completed")
        self.assertTrue(latest.report["retentionProtected"])

    def test_unlisted_backup_file_or_unbound_receipt_prevents_deletion(self):
        first = self.transaction()
        first.execute(self.prepare)
        unknown = first.directory / "backup/extra-user-note.bin"
        write(unknown, b"unlisted private annotation")
        second = self.transaction(2)
        second.execute(self.prepare)
        receipt = local.read(second.directory / "completion.json")
        receipt["anchorRoot"] = str(self.base / "another-installation")
        local.atomic(second.directory / "completion.json", receipt)
        for number in range(3, 7):
            latest = self.transaction(number)
            latest.execute(self.prepare)
        self.assertEqual(unknown.read_bytes(), b"unlisted private annotation")
        self.assertTrue((second.directory / "backup").is_dir())
        self.assertTrue(latest.report["retentionProtected"])

    def test_backup_cleanup_failure_cannot_roll_back_a_verified_update(self):
        with patch.object(local, "retain_backups", side_effect=OSError("fixture"), create=True):
            transaction = self.transaction()
            transaction.execute(self.prepare)
        self.assertEqual(transaction.report["status"], "completed")
        self.assertEqual(local.active_root(self.anchor, self.home), transaction.new)
        self.assertTrue(transaction.report["retentionProtected"])


class ExternalDataPlanTests(unittest.TestCase):
    transaction = plans.PlanTests.transaction

    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("Q_PET_DATA_DIR", None)
        plans.PlanTests.setUp(self)

    def test_preview_binds_external_data_directory_and_apply_rechecks_before_build(self):
        first, second = self.base / "external-a", self.base / "external-b"
        first.mkdir()
        second.mkdir()
        with patch.dict(os.environ, {"Q_PET_DATA_DIR": str(first)}):
            preview = self.transaction(20)
            preview.preview()
        plan = local.read(preview.directory / local.PLAN_FILE)
        self.assertEqual(plan["panelDataRoot"], str(first))
        self.assertNotIn(str(first), json.dumps(local.read(self.anchor / local.REPORT)))
        with patch.dict(os.environ, {"Q_PET_DATA_DIR": str(second)}):
            with self.assertRaisesRegex(local.LocalFailure, "plan_changed"):
                self.transaction(21).execute(plan_id=plan["planId"], plan_hash=plan["planHash"])
        self.assertFalse(self.runtime.calls)


if __name__ == "__main__":
    unittest.main()
