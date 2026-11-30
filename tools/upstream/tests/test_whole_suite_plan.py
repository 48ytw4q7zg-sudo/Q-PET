"""The full application must use the same reviewed plan as its components."""
import unittest
from unittest.mock import patch

import test_local_update_plan as plans

source_tree, fixture, local = plans.source_tree, plans.fixture, plans.local


class WholeRuntime(fixture.FakeRuntime):
    def build(self, source, root, whole=False):
        super().build(source, root)
        if whole:
            fixture.write(root / "runtime/dotnet/dotnet.exe", b"candidate runtime")
            assembly = root / "qpet-program/builds/staged/QPet.Panel.dll"
            fixture.write(assembly, b"candidate panel")
            desktop = root / "qpet-program/desktop"
            fixture.write(desktop / "main.cjs", b"candidate desktop")
            fixture.write(desktop / "node_modules/electron/dist/electron.exe", b"candidate electron")
            fixture.write(desktop / "runtime.json", {"assembly": str(assembly), "dotnet": str(root / "runtime/dotnet/dotnet.exe")})


class WholeSuitePlanTests(unittest.TestCase):
    transaction = plans.PlanTests.transaction

    def setUp(self):
        plans.PlanTests.setUp(self)
        self.runtime = WholeRuntime(self.anchor, self.home)
        fixture.write(self.home / "desktop/main.cjs", b"original desktop")
        fixture.write(self.home / "desktop/runtime.json", {"assembly": "legacy panel"})
        self.enterContext(patch.object(local.stable_release, "verified_commit", return_value=self.proof, create=True))

    def whole(self, number):
        return local.Transaction(self.anchor, self.home, f"{number:032x}", self.runtime, whole=True, locks=self.locks)

    def whole_plan(self):
        transaction = self.whole(20)
        transaction.preview()
        return transaction, local.read(transaction.directory / local.PLAN_FILE)

    def test_whole_preview_binds_program_identity_and_never_builds(self):
        _, plan = self.whole_plan()
        self.assertEqual(plan["scope"], "whole-suite")
        self.assertEqual(plan["fromProgramCommit"], "a" * 40)
        self.assertEqual(plan["fromProgramOwner"], "legacy")
        self.assertEqual(plan["planHash"], local.plan_digest(plan))
        self.assertFalse(self.runtime.calls)

    def test_whole_apply_requires_plan_and_restores_program_on_failure(self):
        with self.assertRaisesRegex(local.LocalFailure, "preview_required"):
            self.whole(2).execute()
        self.assertFalse(self.runtime.calls)
        _, plan = self.whole_plan()
        transaction = self.transaction(21)  # Scope comes from the reviewed plan.
        self.runtime.fail = "panel"
        with self.assertRaises(local.LocalFailure):
            transaction.execute(plan_id=plan["planId"], plan_hash=plan["planHash"])
        transaction.recover("health_failed")
        self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)
        self.assertEqual(local.current_owner(self.home), "legacy")
        self.assertEqual((self.home / "desktop/main.cjs").read_bytes(), b"original desktop")
        self.assertEqual(local.read(self.home / "personal.json"), {"key": "PRIVATE-existing"})
        self.assertTrue(local.read(self.anchor / local.REPORT)["autoRolledBack"])

    def test_whole_apply_switches_program_and_rollback_preserves_private_data(self):
        _, plan = self.whole_plan()
        transaction = self.transaction(21)
        transaction.execute(plan_id=plan["planId"], plan_hash=plan["planHash"])
        self.assertEqual(local.current_owner(self.home), transaction.job)
        self.assertEqual(local.installed(transaction.new, self.home)["qpetProgramCommit"], self.proof["commit"])
        self.assertEqual((self.home / "desktop/main.cjs").read_bytes(), b"candidate desktop")
        fixture.write(self.home / "social/new-history.json", {"new": "retained"})
        rollback = local.Transaction(self.anchor, self.home, f"{22:032x}", self.runtime, rollback=True, locks=self.locks)
        rollback.execute()
        self.assertEqual(local.current_owner(self.home), "legacy")
        self.assertEqual(local.read(self.home / "social/new-history.json"), {"new": "retained"})
        self.assertEqual(local.read(self.home / "personal.json"), {"key": "PRIVATE-existing"})

    def test_same_source_still_upgrades_a_older_program_after_component_update(self):
        state = local.read(self.anchor / "state/install.json")
        state.update(repositoryCommit=self.proof["commit"], qpetProgramCommit="a" * 40)
        local.atomic(self.anchor / "state/install.json", state)
        with patch.object(local, "snapshot", return_value=(source_tree(), {})):
            transaction, plan = self.whole_plan()
        self.assertEqual(local.read(self.anchor / local.REPORT)["status"], "preview_ready")
        self.assertEqual(plan["fromProgramCommit"], "a" * 40)
        self.assertIn("desktop/runtime.json", [item["path"] for item in plan["changes"]])
        self.assertFalse(self.runtime.calls)

    def test_program_change_after_preview_and_missing_ci_block_before_build(self):
        _, plan = self.whole_plan()
        fixture.write(self.home / "desktop/whole-suite-program.json", {"owner": "e" * 32})
        with self.assertRaisesRegex(local.LocalFailure, "plan_changed"):
            self.transaction(21).execute(plan_id=plan["planId"], plan_hash=plan["planHash"])
        (self.home / "desktop/whole-suite-program.json").unlink()
        with patch.object(local.stable_release, "verified_commit", side_effect=local.Blocked("no proof"), create=True):
            with self.assertRaisesRegex(local.LocalFailure, "plan_changed"):
                self.transaction(22).execute(plan_id=plan["planId"], plan_hash=plan["planHash"])
        self.assertFalse(self.runtime.calls)

    def test_historic_whole_installer_is_rejected_without_running_it(self):
        incoming = source_tree("1.0.1")
        incoming["tools/upstream/local_update.py"] = ("100644", b"PLAN_PROTOCOL = 1\n")
        with self.assertRaisesRegex(local.LocalFailure, "updater_unsupported"):
            local.require_whole_suite_protocol(incoming)
        incoming = source_tree("1.0.1")
        incoming["tools/Install-QPetSuite.ps1"] = ("100644", b"# legacy installer writes to live home\n")
        with self.assertRaisesRegex(local.LocalFailure, "updater_unsupported"):
            local.require_whole_suite_protocol(incoming)
        self.assertFalse(self.runtime.calls)


if __name__ == "__main__":
    unittest.main()
