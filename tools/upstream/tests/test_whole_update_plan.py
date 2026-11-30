from __future__ import annotations

from dataclasses import asdict, replace
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_local_update_plan as plans
from upstream_lib import git_blob_sha
import suite_program
import suite_release

local, fixture = plans.local, plans.fixture


def index(tree, commit):
    return {"schemaVersion": 1, "commit": commit, "files": {
        name: {"mode": mode, "blob": git_blob_sha(payload)} for name, (mode, payload) in tree.items()}}


class WholeRuntime(plans.PlanRuntime):
    def build(self, source, root, *, whole=False):
        super().build(source, root)
        if whole:
            stage = root / "qpet-program"
            assembly = stage / "builds/fixture/QPet.Panel.dll"
            dotnet = root / "runtime/dotnet.exe"
            fixture.write(assembly, b"candidate-program")
            fixture.write(dotnet, b"fixture-host")
            fixture.write(stage / "desktop/node_modules/electron/dist/electron.exe", b"fixture-electron")
            fixture.write(stage / "desktop/main.cjs", b"candidate-desktop")
            fixture.write(stage / "desktop/runtime.json", lease_runtime(stage, assembly, dotnet))


def lease_runtime(home, assembly, dotnet=None):
    return {"assembly": str(assembly), "dotnet": str(dotnet or home / "runtime/dotnet.exe"),
        "programLeaseProtocol": 1, "activeProgramProtocol": 1, "dataHome": str(home), "qpetHome": str(home), "assemblySha256": hashlib.sha256(assembly.read_bytes()).hexdigest(),
        "desktopMainSha256": hashlib.sha256((home / "desktop/main.cjs").read_bytes()).hexdigest()}


class WholePlanTests(unittest.TestCase):
    transaction = plans.PlanTests.transaction

    def setUp(self):
        plans.PlanTests.setUp(self)
        self.enterContext(patch.dict("os.environ", {"CODEX_HOME": str(self.base / "codex")}))
        self.runtime = WholeRuntime(self.anchor, self.home)
        self.old_tree, self.new_tree = plans.source_tree(), plans.source_tree("1.0.1")
        self.release = suite_release.SuiteRelease("q-pet-suite-2026.11.30-bbbbbbb", "b" * 40,
            "Q-PET-Suite-q-pet-suite-2026.11.30-bbbbbbb-Windows-x64.zip",
            "https://github.com/48ytw4q7zg-sudo/Q-PET/releases/download/q-pet-suite-2026.11.30-bbbbbbb/Q-PET-Suite-q-pet-suite-2026.11.30-bbbbbbb-Windows-x64.zip",
            127, "8" * 64)
        self.release_lookup = self.enterContext(patch.object(suite_release, "official_release", return_value=self.release))
        self.enterContext(patch.object(suite_release, "require_successor"))
        self.ci = self.enterContext(patch.object(local.stable_release, "verified_commit", return_value=self.proof, create=True))
        self.enterContext(patch.object(suite_release, "official_index", side_effect=lambda client, commit:
            index(self.old_tree if commit == "a" * 40 else self.new_tree, commit)))
        self.enterContext(patch.object(suite_release, "download_release"))
        self.enterContext(patch.object(suite_release, "staged_source", side_effect=lambda archive, dest, release, trusted:
            local.write_verified_source(self.new_tree, dest, release.commit)))
        fixture.write(self.home / "desktop/main.cjs", b"original-desktop")
        assembly = self.home / "builds/original/QPet.Panel.dll"
        fixture.write(assembly, b"original-program")
        host = self.home / "runtime/dotnet.exe"
        fixture.write(host, b"fixture-host")
        fixture.write(assembly.parent / suite_program.CAPABILITY, {"programLeaseProtocol": 1, "activeProgramProtocol": 1,
            "qpetHome": str(self.home), "assemblySha256": hashlib.sha256(assembly.read_bytes()).hexdigest(),
            "dotnet": str(host), "dotnetSha256": hashlib.sha256(host.read_bytes()).hexdigest()})
        fixture.write(self.home / "desktop/runtime.json", lease_runtime(self.home, assembly))
        fixture.write(self.home / "desktop-profile/private.json", b"private-profile")

    def whole_preview(self, number=1):
        transaction = self.transaction(number)
        transaction.preview("whole-release")
        return transaction, local.read(transaction.directory / local.PLAN_FILE)

    def test_whole_release_uses_the_same_immutable_preview_and_never_builds(self):
        transaction, plan = self.whole_preview()
        self.assertEqual(plan["scope"], "qpet-program-and-upstream-components")
        self.assertEqual(plan["mode"], "whole-release")
        self.assertEqual(plan["release"], asdict(self.release))
        self.assertEqual(plan["risk"], "high")
        self.assertEqual(plan["planHash"], local.plan_digest(plan))
        self.assertEqual(local.read(self.anchor / local.REPORT)["preview"]["release"], asdict(self.release))
        self.assertEqual(self.ci.call_args.args[1], self.release.commit)
        self.assertFalse(self.runtime.calls)
        self.assertFalse((self.anchor / local.JOURNAL).exists())
        self.assertEqual((self.home / "desktop/main.cjs").read_bytes(), b"original-desktop")

    def test_unlisted_personal_source_is_not_silently_discarded_by_whole_preview(self):
        fixture.write(self.source / "panel/PersonalFeature.cs", b"user-owned source")
        with self.assertRaisesRegex(local.LocalFailure, "source_modified"):
            self.whole_preview()
        self.assertFalse(self.runtime.calls)
        self.assertEqual((self.source / "panel/PersonalFeature.cs").read_bytes(), b"user-owned source")

    def test_old_installed_program_cannot_borrow_the_candidates_startup_capability(self):
        fixture.write(self.home / "desktop/runtime.json", {"original": True})
        with self.assertRaisesRegex(local.LocalFailure, "program_bootstrap_required"):
            self.whole_preview()
        self.assertFalse(self.runtime.calls)
        self.assertFalse(self.release_lookup.called)

    def test_candidate_installer_without_staging_is_refused_before_build(self):
        self.new_tree["tools/Install-QPetSuite.ps1"] = ("100644",
            b"param([switch]$SkipQPet) # historical installer writes the live program\n")
        ledger = "".join(hashlib.sha256(payload).hexdigest() + "  " + name + "\n"
            for name, (_, payload) in sorted(self.new_tree.items()) if name != "SHA256SUMS.txt")
        self.new_tree["SHA256SUMS.txt"] = ("100644", ledger.encode())
        for number, mode in enumerate(("whole", "whole-release"), 20):
            with self.subTest(mode=mode), patch.object(local, "snapshot", return_value=(self.new_tree, {})):
                with self.assertRaisesRegex(local.LocalFailure, "updater_unsupported"):
                    self.transaction(number).preview(mode)
            self.assertFalse(self.runtime.calls)
            self.assertFalse((self.anchor / local.JOURNAL).exists())
            self.assertEqual((self.home / "desktop/main.cjs").read_bytes(), b"original-desktop")

    def test_external_personal_data_override_cannot_claim_a_complete_backup(self):
        with patch.dict("os.environ", {"Q_PET_DATA_DIR": str(self.base / "outside-data")}), self.assertRaisesRegex(local.LocalFailure, "program_bootstrap_required"):
            self.whole_preview()
        self.assertFalse(self.runtime.calls)

    def test_same_home_data_override_does_not_bind_the_isolated_program_stage(self):
        with patch.dict("os.environ", {"Q_PET_DATA_DIR": str(self.home)}):
            _, plan = self.whole_preview()
            self.transaction(2).execute(plan_id=plan["planId"], plan_hash=plan["planHash"])
        self.assertEqual(suite_program.current_owner(self.home), f"{2:032x}")

    def test_legacy_codex_entry_is_refused_until_the_exact_binary_has_a_probed_receipt(self):
        assembly = self.home / "builds/old-mcp/QPet.Panel.dll"
        fixture.write(assembly, b"old mcp fixture")
        dotnet = self.home / "runtime/dotnet.exe"
        fixture.write(dotnet, b"fixture-host")
        config = self.base / "codex/config.toml"
        fixture.write(config, ('[mcp_servers.q-pet]\ncommand = ' + json.dumps(str(dotnet)) +
            '\nargs = [' + json.dumps(str(assembly)) + ', "--mcp"]\n').encode())
        with self.assertRaisesRegex(local.LocalFailure, "program_bootstrap_required"):
            self.whole_preview()
        self.assertFalse(self.runtime.calls)
        fixture.write(assembly.parent / suite_program.CAPABILITY, {"programLeaseProtocol": 1, "activeProgramProtocol": 1,
            "qpetHome": str(self.home), "assemblySha256": hashlib.sha256(assembly.read_bytes()).hexdigest(),
            "dotnet": str(dotnet), "dotnetSha256": hashlib.sha256(dotnet.read_bytes()).hexdigest()})
        _, plan = self.whole_preview(2)
        self.assertEqual(plan["mode"], "whole-release")

    def test_unregistered_legacy_build_is_still_blocked_for_cached_launchers(self):
        fixture.write(self.home / "builds/retained-legacy/QPet.Panel.dll", b"unaware legacy program")
        with self.assertRaisesRegex(local.LocalFailure, "program_bootstrap_required"):
            self.whole_preview()
        self.assertFalse(self.runtime.calls)

    def test_whole_confirmation_revalidates_release_ci_and_new_local_files(self):
        for scenario in ("release", "ci", "local-file", "scope", "program"):
            with self.subTest(scenario=scenario):
                transaction, plan = self.whole_preview(20 + len(list((self.anchor / "updates").iterdir())) if (self.anchor / "updates").exists() else 20)
                next_job = self.transaction(int(transaction.job, 16) + 1)
                extra = self.source / "panel/PersonalFeature.cs"
                program_extra = self.home / "desktop/user-settings.json"
                if scenario == "release": self.release_lookup.return_value = replace(self.release, sha256="9" * 64)
                if scenario == "ci": self.ci.side_effect = local.Blocked("changed CI attempt")
                if scenario == "local-file": fixture.write(extra, b"added after preview")
                if scenario == "program": fixture.write(program_extra, b"local program customization")
                if scenario == "scope":
                    plan["scope"] = "upstream-components-and-controller"
                    plan["planHash"] = local.plan_digest(plan)
                    local.atomic(transaction.directory / local.PLAN_FILE, plan)
                try:
                    with self.assertRaises(local.LocalFailure):
                        next_job.execute(plan_id=plan["planId"], plan_hash=plan["planHash"])
                finally:
                    self.release_lookup.return_value = self.release
                    self.ci.side_effect = None
                    extra.unlink(missing_ok=True)
                    program_extra.unlink(missing_ok=True)
                self.assertFalse(self.runtime.calls)
                self.assertFalse((transaction.directory / "plan-consumed.json").exists())

    def test_component_source_already_current_still_allows_reviewed_program_rebuild(self):
        self.new_tree = self.old_tree
        _, plan = self.whole_preview()
        self.assertEqual(plan["changes"], [])
        self.assertEqual(plan["scope"], "qpet-program-and-upstream-components")
        self.assertFalse(self.runtime.calls)

    def test_whole_main_reuses_exact_ci_source_without_requiring_a_published_bundle(self):
        transaction = self.transaction(1)
        transaction.preview("whole")
        plan = local.read(transaction.directory / local.PLAN_FILE)
        self.assertEqual(plan["mode"], "whole")
        self.assertEqual(plan["scope"], "qpet-program-and-upstream-components")
        self.assertIsNone(plan["release"])
        self.assertEqual(plan["candidateCommit"], self.proof["commit"])
        self.assertFalse(self.release_lookup.called)
        self.assertFalse(self.runtime.calls)
        applied = self.transaction(2)
        applied.execute(plan_id=plan["planId"], plan_hash=plan["planHash"])
        self.assertEqual(suite_program.current_owner(self.home), applied.job)
        self.assertEqual(local.installed(applied.new, self.home)["localUpdateChannel"], "whole")

    def test_confirmed_whole_switch_and_rollback_keep_personal_data(self):
        _, plan = self.whole_preview()
        transaction = self.transaction(2)
        transaction.execute(plan_id=plan["planId"], plan_hash=plan["planHash"])
        self.assertEqual(suite_program.current_owner(self.home), transaction.job)
        self.assertEqual((self.home / "desktop/main.cjs").read_bytes(), b"candidate-desktop")
        self.assertEqual(local.installed(transaction.new, self.home)["wholeSuiteProgram"], transaction.job)
        self.assertEqual((self.home / "desktop-profile/private.json").read_bytes(), b"private-profile")
        fixture.write(self.home / "personal.json", {"future": "newer personal data"})
        rollback = local.Transaction(self.anchor, self.home, f"{3:032x}", self.runtime, rollback=True, locks=self.locks)
        rollback.execute()
        self.assertEqual(suite_program.current_owner(self.home), "legacy")
        self.assertEqual((self.home / "desktop/main.cjs").read_bytes(), b"original-desktop")
        self.assertEqual(local.read(self.home / "personal.json"), {"future": "newer personal data"})

    def test_failure_after_program_switch_restores_program_and_pointer(self):
        _, plan = self.whole_preview()
        transaction = self.transaction(2)
        self.runtime.fail = "panel"
        with self.assertRaisesRegex(local.LocalFailure, "health_failed"):
            transaction.execute(plan_id=plan["planId"], plan_hash=plan["planHash"])
        self.assertEqual(suite_program.current_owner(self.home), transaction.job)
        transaction.recover("health_failed")
        self.assertEqual(suite_program.current_owner(self.home), "legacy")
        self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)
        self.assertEqual((self.home / "desktop/main.cjs").read_bytes(), b"original-desktop")
        self.assertTrue(local.read(self.anchor / local.REPORT)["autoRolledBack"])
        self.assertTrue((transaction.directory / "backup/qpet/personal.json").is_file())


if __name__ == "__main__": unittest.main()
