from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_local_update as fixture
from upstream_lib import git, tree_digest

local = fixture.local


class PlanRuntime(fixture.FakeRuntime):
    def build(self, source, root):
        # The real installer copies the selected source into a new runtime; it
        # does not rewrite the source fixture as the older generic fake did.
        paths = [source / "deploy/components.lock.json", source / "vendor/maibot-onebot/plugin.py"]
        selected = {path: path.read_bytes() for path in paths}
        super().build(source, root)
        for path, payload in selected.items(): path.write_bytes(payload)
        fixture.write(root / "instances/maibot/plugins/adapter/plugin.py", selected[paths[1]])


def source_tree(version="1.0.0"):
    files = {
        "tools/Install-QPetSuite.ps1": b"param([switch]$StageQPet) # fixture installer, not executed\n",
        "tools/upstream/manage.py": b"# fixture\n",
        "tools/upstream/local_update.py": b"PLAN_PROTOCOL = 1\nWHOLE_SUITE_PROTOCOL = 1\n",
        "deploy/upstream-policy.json": b"{}\n",
        "deploy/components.lock.json": json.dumps({"components": {"maiOneBot": {
            "version": version, "sourceCommit": "c" * 40, "pluginDirectory": "adapter"}}}).encode(),
        "vendor/maibot-onebot/plugin.py": version.encode(),
    }
    files["SHA256SUMS.txt"] = "".join(hashlib.sha256(value).hexdigest() + "  " + name + "\n" for name, value in sorted(files.items())).encode()
    return {name: ("100644", value) for name, value in files.items()}


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.anchor, self.home, self.source = self.base / "suite", self.base / "home", self.base / "repository"
        fixture.install(self.anchor, self.home, self.source)
        fixture.write(self.home / "personal.json", {"key": "PRIVATE-existing"})
        for name, (_, payload) in source_tree().items(): fixture.write(self.source / name, payload)
        fixture.write(self.anchor / "instances/maibot/plugins/adapter/plugin.py", b"1.0.0")
        self.runtime = PlanRuntime(self.anchor, self.home)
        self.locks = self.enterContext(local.LifecycleLocks(self.anchor, self.home))
        self.proof = {"commit": "b" * 40, "workflowId": 17, "runId": 91, "runAttempt": 1,
                      "url": "https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/91"}
        self.enterContext(patch.object(local.stable_release, "verified_main", return_value=self.proof))
        self.enterContext(patch.object(local, "snapshot", return_value=(source_tree("1.0.1"), {})))

    def transaction(self, number):
        return local.Transaction(self.anchor, self.home, f"{number:032x}", self.runtime, locks=self.locks)

    def preview(self):
        transaction = self.transaction(1)
        transaction.preview()
        return transaction, local.read(transaction.directory / local.PLAN_FILE)

    def test_default_preview_only_stages_exact_verified_source_without_runtime_calls(self):
        before = (self.anchor / "config/suite.json").read_bytes()
        transaction, plan = self.preview()
        self.assertEqual(plan["mode"], "stable")
        self.assertEqual(plan["candidateCommit"], self.proof["commit"])
        self.assertEqual(plan["sourceSha256"], tree_digest(source_tree("1.0.1")))
        self.assertEqual(plan["planHash"], local.plan_digest(plan))
        self.assertEqual(plan["versions"][0]["toVersion"], "1.0.1")
        self.assertIn("vendor/maibot-onebot/plugin.py", [row["path"] for row in plan["changes"]])
        self.assertEqual(local.read(self.anchor / local.REPORT)["status"], "preview_ready")
        self.assertFalse(self.runtime.calls)
        self.assertFalse((self.anchor / local.POINTER).exists())
        self.assertFalse((self.anchor / local.JOURNAL).exists())
        self.assertEqual((self.anchor / "config/suite.json").read_bytes(), before)
        self.assertNotIn("PRIVATE", json.dumps(plan))

    def test_apply_needs_exact_confirmed_plan_and_is_single_use(self):
        _, plan = self.preview()
        transaction = self.transaction(2)
        transaction.execute(plan_id=plan["planId"], plan_hash=plan["planHash"])
        self.assertEqual(local.active_root(self.anchor, self.home), transaction.new)
        self.assertEqual(local.installed(transaction.new, self.home)["repositoryCommit"], self.proof["commit"])
        self.assertEqual(local.installed(transaction.new, self.home)["localUpdateChannel"], "stable")
        self.assertTrue(local.read(transaction.directory / "backup/inventory.json")["qpet"])
        self.assertEqual(local.read(transaction.new / "config/suite.json")["model"]["apiKey"], "PRIVATE-test-key")
        calls = list(self.runtime.calls)
        with self.assertRaisesRegex(local.LocalFailure, "plan_changed"):
            self.transaction(3).execute(plan_id=plan["planId"], plan_hash=plan["planHash"])
        self.assertEqual(self.runtime.calls, calls)

    def test_direct_apply_without_preview_never_builds_or_stops(self):
        with self.assertRaisesRegex(local.LocalFailure, "preview_required"):
            self.transaction(1).execute()
        self.assertFalse(self.runtime.calls)

    def test_oversized_preview_is_rejected_before_publishing_an_unreadable_report(self):
        transaction = self.transaction(1)
        with patch.object(local, "PLAN_BYTE_LIMIT", 64), self.assertRaisesRegex(local.LocalFailure, "plan_too_large"):
            transaction.preview()
        self.assertFalse((transaction.directory / local.PLAN_FILE).exists())
        self.assertNotEqual(local.read(self.anchor / local.REPORT)["status"], "preview_ready")
        self.assertFalse(self.runtime.calls)

    def test_plan_digest_tamper_source_drift_and_failed_ci_are_rejected_before_build(self):
        for scenario in ("hash", "plan", "original", "candidate", "ci"):
            with self.subTest(scenario=scenario):
                # Each independent fixture uses its own immutable plan.
                transaction = self.transaction(10 + len(list((self.anchor / "updates").iterdir())) if (self.anchor / "updates").exists() else 10)
                transaction.preview()
                plan = local.read(transaction.directory / local.PLAN_FILE)
                plan_hash = plan["planHash"]
                undo = None
                if scenario == "hash": plan_hash = "0" * 64
                elif scenario == "plan":
                    altered = copy.deepcopy(plan); altered["candidateCommit"] = "d" * 40
                    local.atomic(transaction.directory / local.PLAN_FILE, altered)
                elif scenario in {"original", "candidate"}:
                    path = (self.source if scenario == "original" else transaction.source) / "vendor/maibot-onebot/plugin.py"
                    original = path.read_bytes(); path.write_bytes(b"changed after preview")
                    undo = lambda: path.write_bytes(original)
                next_job = self.transaction(int(transaction.job, 16) + 1)
                try:
                    if scenario == "ci":
                        with patch.object(local.stable_release, "verified_main", side_effect=local.Blocked("new attempt")):
                            with self.assertRaises(local.LocalFailure): next_job.execute(plan_id=plan["planId"], plan_hash=plan_hash)
                    else:
                        with self.assertRaises(local.LocalFailure): next_job.execute(plan_id=plan["planId"], plan_hash=plan_hash)
                finally:
                    if undo: undo()
                self.assertFalse(self.runtime.calls)
                self.assertFalse((self.anchor / local.POINTER).exists())

    def test_advanced_requires_separate_confirmation_even_with_valid_hash(self):
        transaction, plan = self.preview()
        plan["mode"] = "advanced"; plan["planHash"] = local.plan_digest(plan)
        local.atomic(transaction.directory / local.PLAN_FILE, plan)
        with self.assertRaisesRegex(local.LocalFailure, "advanced_confirmation_required"):
            self.transaction(2).execute(plan_id=plan["planId"], plan_hash=plan["planHash"])
        self.assertFalse(self.runtime.calls)

    def test_advanced_preview_and_confirm_pin_the_same_upstream_candidates(self):
        checked = {"lastSuccess": {"components": [{"id": "maiOneBot", "status": "available",
                    "candidateVersion": "1.0.1", "candidateCommit": "d" * 40}]}}

        def prepare(base, client, policy, lock, report, destination, branch):
            git(base, "worktree", "add", "--detach", str(destination), isolated=True)
            for name, (_, payload) in source_tree("1.0.1").items(): fixture.write(destination / name, payload)
            git(destination, "add", "-A", isolated=True)
            return {"stage": {"status": "ready"}}

        with patch.object(local.manage, "load_configuration", return_value=({}, {})), \
                patch.object(local.manage, "check", return_value=checked), patch.object(local.manage, "prepare", side_effect=prepare):
            transaction = self.transaction(1)
            transaction.preview("advanced")
            plan = local.read(transaction.directory / local.PLAN_FILE)
            self.assertEqual(plan["mode"], "advanced")
            self.assertEqual(plan["upstreamCandidates"][0]["candidateCommit"], "d" * 40)
            self.assertIsNone(plan["validation"])
            self.assertFalse(self.runtime.calls)
            # A retargeted tag after preview must not quietly become the build.
            checked["lastSuccess"]["components"][0]["candidateCommit"] = "e" * 40
            with self.assertRaisesRegex(local.LocalFailure, "plan_changed"):
                self.transaction(2).execute(plan_id=plan["planId"], plan_hash=plan["planHash"], advanced_confirmed=True)
            self.assertFalse(self.runtime.calls)
            self.assertFalse((transaction.directory / "plan-consumed.json").exists())
            checked["lastSuccess"]["components"][0]["candidateCommit"] = "d" * 40
            accepted = self.transaction(3)
            accepted.execute(plan_id=plan["planId"], plan_hash=plan["planHash"], advanced_confirmed=True)
            self.assertEqual(local.active_root(self.anchor, self.home), accepted.new)
            self.assertEqual(local.installed(accepted.new, self.home)["localUpdateChannel"], "advanced")

    def test_preview_never_recovers_or_stops_an_unfinished_switch(self):
        local.atomic(self.anchor / local.JOURNAL, {"jobId": "f" * 32, "phase": "copying"})
        transaction = self.transaction(1)
        with self.assertRaisesRegex(local.LocalFailure, "recovery_required"):
            transaction.preview()
        transaction.recover("recovery_required")
        report = local.read(self.anchor / local.REPORT)
        self.assertTrue(report["recoveryRequired"])
        self.assertFalse(self.runtime.calls)
        self.assertEqual(local.read(self.anchor / local.JOURNAL)["phase"], "copying")

    def test_first_generation_can_explicitly_recover_after_a_blocking_lock_is_released(self):
        _, plan = self.preview()
        interrupted = self.transaction(2)
        with patch.object(self.runtime, "configure", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            interrupted.execute(plan_id=plan["planId"], plan_hash=plan["planHash"])
        self.assertFalse((self.anchor / local.POINTER).exists())
        self.locks.close()
        before = sum(name == "build" for name, _ in self.runtime.calls)
        with local.exclusive(self.anchor / "state/control.lock"), patch.object(local, "WindowsRuntime", return_value=self.runtime):
            with fixture.competing_lock(interrupted.new):
                self.assertEqual(local.work(self.anchor, self.home, f"{3:032x}", False, resume_only=True), 1)
            failed = local.read(self.anchor / local.REPORT)
            self.assertTrue(failed["recoveryRequired"])
            self.assertFalse(failed["rollbackAvailable"])
            self.assertEqual(local.work(self.anchor, self.home, f"{4:032x}", False, resume_only=True), 0)
        report = local.read(self.anchor / local.REPORT)
        self.assertEqual(report["status"], "recovered")
        self.assertEqual(report["action"], "recover")
        self.assertTrue(report["recoveryVerified"])
        self.assertFalse(report["recoveryRequired"])
        self.assertEqual(local.read(self.anchor / local.JOURNAL)["phase"], "recovered")
        self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)
        self.assertEqual(sum(name == "build" for name, _ in self.runtime.calls), before)

    def test_expired_plan_and_older_controller_are_rejected(self):
        transaction, plan = self.preview()
        plan["createdAt"] = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=2)).isoformat()
        plan["expiresAt"] = (dt.datetime.fromisoformat(plan["createdAt"]) + dt.timedelta(days=1)).isoformat()
        plan["planHash"] = local.plan_digest(plan)
        local.atomic(transaction.directory / local.PLAN_FILE, plan)
        with self.assertRaisesRegex(local.LocalFailure, "plan_expired"):
            self.transaction(2).execute(plan_id=plan["planId"], plan_hash=plan["planHash"])
        incoming = source_tree("1.0.2")
        incoming["tools/upstream/local_update.py"] = ("100644", b"# pre-preview controller\n")
        with self.assertRaisesRegex(local.LocalFailure, "updater_unsupported"):
            local.require_plan_protocol(incoming)
        self.assertFalse(self.runtime.calls)

    def test_source_modified_during_build_is_rejected_before_stopping_old_program(self):
        _, plan = self.preview()
        def changed(source, root):
            self.runtime.call("test", root)
            (source / "vendor/maibot-onebot/plugin.py").write_bytes(b"build changed tracked source")
        with patch.object(self.runtime, "test", side_effect=changed), self.assertRaisesRegex(local.LocalFailure, "plan_changed"):
            self.transaction(2).execute(plan_id=plan["planId"], plan_hash=plan["planHash"])
        self.assertFalse(any(name in {"stop", "stop_panel", "configure"} for name, _ in self.runtime.calls))
        self.assertFalse((self.anchor / local.JOURNAL).exists())

    def test_plan_expiring_during_build_is_rechecked_before_stopping_old_program(self):
        _, plan = self.preview()
        original_datetime = local.dt.datetime
        class Later(original_datetime):
            @classmethod
            def now(cls, tz=None): return original_datetime.now(tz) + dt.timedelta(days=2)
        def expired(source, root):
            self.runtime.call("test", root)
            self.enterContext(patch.object(local.dt, "datetime", Later))
        with patch.object(self.runtime, "test", side_effect=expired), self.assertRaisesRegex(local.LocalFailure, "plan_expired"):
            self.transaction(2).execute(plan_id=plan["planId"], plan_hash=plan["planHash"])
        self.assertFalse(any(name in {"stop", "stop_panel", "configure"} for name, _ in self.runtime.calls))
        self.assertFalse((self.anchor / local.JOURNAL).exists())


if __name__ == "__main__": unittest.main()
