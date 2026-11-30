"""Immutable local preview and exact Q-PET CI gates; no network or bot login."""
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import local_update as local
import local_preview as preview
from upstream_lib import tree_digest
from upstream_lib import git

OLD, NEW, HEAD = "a" * 40, "b" * 40, "c" * 40
NOW = dt.datetime(2026, 11, 30, 12, tzinfo=dt.timezone.utc)


class OfficialFixture:
    def __init__(self):
        self.head = HEAD
        self.run = {"id": 23, "run_attempt": 1, "head_sha": NEW, "head_branch": "main",
                    "event": "push", "path": ".github/workflows/suite.yml", "status": "completed",
                    "conclusion": "success", "repository": {"full_name": preview.REPOSITORY},
                    "head_repository": {"full_name": preview.REPOSITORY}}
        self.jobs = [{"id": i + 100, "run_id": 23, "run_attempt": 1, "head_sha": NEW,
                      "name": name, "status": "completed", "conclusion": "success",
                      "steps": [{"name": step, "status": "completed", "conclusion": "success"}
                                for step in steps]}
                     for i, (name, steps) in enumerate(preview.REQUIRED_JOBS.items())]
        self.diverged = False

    def get_json(self, url):
        path = url.split("/" + preview.REPOSITORY + "/", 1)[1]
        if path == "git/ref/heads/main":
            return {"object": {"type": "commit", "sha": self.head}}
        if path.startswith("actions/workflows/suite.yml/runs?"):
            return {"total_count": 1, "workflow_runs": [copy.deepcopy(self.run)]}
        if path == "actions/runs/23":
            return copy.deepcopy(self.run)
        if path.startswith("actions/runs/23/attempts/1/jobs?"):
            return {"total_count": len(self.jobs), "jobs": copy.deepcopy(self.jobs)}
        if path.startswith("compare/"):
            base, head = path.removeprefix("compare/").split("...")
            return {"status": "diverged" if self.diverged else "ahead",
                    "base_commit": {"sha": base}, "merge_base_commit": {"sha": OLD if self.diverged else base}}
        raise AssertionError("Unexpected official endpoint: " + path)


class StableGateTests(unittest.TestCase):
    def test_stable_uses_exact_green_main_sha_and_reports_newer_unverified_head(self):
        client = OfficialFixture()
        candidate = preview.stable_candidate(client, OLD)
        self.assertEqual(candidate["commit"], NEW)
        self.assertEqual(candidate["ci"]["runId"], 23)
        self.assertEqual(candidate["ci"]["runAttempt"], 1)
        self.assertEqual(candidate["ci"]["mainHeadCommit"], HEAD)
        self.assertTrue(candidate["ci"]["usingPreviousVerified"])

    def test_success_label_cannot_hide_skipped_missing_or_failed_required_checks(self):
        for mutation in ("missing-job", "skip-job", "fail-job", "skip-step", "wrong-head", "wrong-attempt"):
            with self.subTest(mutation=mutation):
                client = OfficialFixture()
                if mutation == "missing-job": client.jobs.pop()
                elif mutation == "skip-job": client.jobs[-1]["conclusion"] = "skipped"
                elif mutation == "fail-job": client.jobs[-1]["conclusion"] = "failure"
                elif mutation == "skip-step": client.jobs[-1]["steps"][-1]["conclusion"] = "skipped"
                elif mutation == "wrong-head": client.jobs[-1]["head_sha"] = OLD
                else: client.jobs[-1]["run_attempt"] = 2
                with self.assertRaises(preview.PreviewFailure):
                    preview.stable_candidate(client, OLD)

    def test_fork_pr_workflow_or_wrong_commit_cannot_claim_stable_ci(self):
        for key, value in (("event", "pull_request"), ("head_branch", "feature"),
                           ("path", ".github/workflows/other.yml"), ("head_repository", {"full_name": "fork/Q-PET"}),
                           ("repository", {"full_name": "fork/Q-PET"}), ("status", "in_progress")):
            with self.subTest(key=key):
                client = OfficialFixture()
                client.run[key] = value
                with self.assertRaises(preview.PreviewFailure):
                    preview.stable_candidate(client, OLD)

    def test_stable_rejects_unproven_downgrade_or_diverged_installation(self):
        client = OfficialFixture()
        client.diverged = True
        with self.assertRaises(preview.PreviewFailure) as error:
            preview.stable_candidate(client, OLD)
        self.assertEqual(error.exception.code, "stable_diverged")

    def test_skipped_latest_success_falls_back_to_an_older_complete_run(self):
        client = OfficialFixture()
        original = client.get_json
        newer = {**client.run, "id": 24, "head_sha": HEAD}
        def response(url):
            if "actions/workflows/suite.yml/runs?" in url:
                return {"workflow_runs": [newer, client.run]}
            if url.endswith("actions/runs/24"): return copy.deepcopy(newer)
            if "actions/runs/24/attempts/1/jobs?" in url:
                jobs = [{**row, "run_id": 24, "head_sha": HEAD} for row in client.jobs[:-1]]
                return {"jobs": jobs, "total_count": len(jobs)}
            return original(url)
        client.get_json = response
        self.assertEqual(preview.stable_candidate(client, OLD)["commit"], NEW)


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="qpet-preview-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.anchor, self.home = self.root / "suite", self.root / "personal"
        self.anchor.mkdir(); self.home.mkdir()
        self.source = self.root / "installed-source"
        self.old_tree = {name: ("100644", body) for name, body in {
            "tools/Install-QPetSuite.ps1": b"# fixture\n", "tools/upstream/manage.py": b"# fixture\n",
            "deploy/components.lock.json": b'{}\n', "deploy/upstream-policy.json": b'{}\n',
            "README.md": b"old\n"}.items()}
        ledger = "".join(hashlib.sha256(body).hexdigest() + "  " + name + "\n"
                         for name, (_, body) in sorted(self.old_tree.items())).encode()
        self.old_tree["SHA256SUMS.txt"] = ("100644", ledger)
        self.new_tree = copy.deepcopy(self.old_tree)
        self.new_tree["README.md"] = ("100644", b"new\n")
        preview.write_source(self.old_tree, self.source, OLD)
        self.client = OfficialFixture()

        class Transaction:
            pass
        self.transaction = Transaction()
        self.transaction.anchor, self.transaction.home = self.anchor, self.home
        self.transaction.old, self.transaction.job = self.anchor, "1" * 32
        self.transaction.old_state = {"repository": str(self.source), "repositoryCommit": OLD}
        self.transaction.report = {"fromCommit": OLD}
        self.transaction.source = self.root / "candidate-source"
        self.transaction.stage = lambda *args, **kwargs: None
        self.clock = NOW
        self.manager = preview.PreviewManager(self.transaction, local.source_snapshot, self.client, lambda: self.clock)

    def source_archive(self, client, repository, commit, exclusions):
        self.assertEqual(repository, preview.REPOSITORY)
        tree = self.old_tree if commit == OLD else self.new_tree
        return tree, {"upstreamTreeSha256": tree_digest(tree)}

    def create(self):
        with patch.object(preview, "snapshot", side_effect=self.source_archive):
            return self.manager.create("stable")

    def test_preview_does_not_activate_or_write_personal_data_and_contains_full_file_list(self):
        (self.home / "settings.json").write_bytes(b'{"unknown":{"keep":true}}')
        before = (self.home / "settings.json").read_bytes()
        result = self.create()
        self.assertEqual(result["candidateCommit"], NEW)
        self.assertEqual(result["files"], [{"path": "README.md", "change": "modified"}])
        self.assertEqual(result["channel"], "stable")
        self.assertFalse((self.anchor / local.POINTER).exists())
        self.assertEqual((self.home / "settings.json").read_bytes(), before)
        self.assertNotIn(str(self.home), json.dumps(result))

    def test_apply_requires_matching_unexpired_unchanged_preview_and_rechecks_ci(self):
        result = self.create()
        with patch.object(preview, "snapshot", side_effect=self.source_archive):
            record = self.manager.validate(result["id"], result["digest"], False)
            self.manager.stage(record)
        self.assertEqual((self.transaction.source / "README.md").read_bytes(), b"new\n")
        self.client.jobs[-1]["conclusion"] = "failure"
        with self.assertRaises(preview.PreviewFailure):
            self.manager.validate(result["id"], result["digest"], False)

    def test_expired_replaced_digest_or_mutated_source_preview_is_rejected(self):
        result = self.create()
        with self.assertRaises(preview.PreviewFailure):
            self.manager.validate(result["id"], "0" * 64, False)
        self.clock = NOW + dt.timedelta(days=2)
        with self.assertRaises(preview.PreviewFailure) as error:
            self.manager.validate(result["id"], result["digest"], False)
        self.assertEqual(error.exception.code, "preview_expired")
        self.clock = NOW
        source = self.anchor / "updates/previews" / result["id"] / "source/README.md"
        source.write_bytes(b"replaced without review\n")
        with self.assertRaises(preview.PreviewFailure) as error:
            self.manager.validate(result["id"], result["digest"], False)
        self.assertEqual(error.exception.code, "preview_changed")

    def test_current_source_change_invalidates_preview_instead_of_discarding_local_code(self):
        result = self.create()
        (self.source / "README.md").write_bytes(b"user edit after preview\n")
        with self.assertRaises(preview.PreviewFailure) as error:
            self.manager.validate(result["id"], result["digest"], False)
        self.assertEqual(error.exception.code, "preview_changed")

    def test_new_main_or_ci_attempt_invalidates_the_confirmation(self):
        result = self.create()
        self.client.head = "d" * 40
        with self.assertRaises(preview.PreviewFailure) as error:
            self.manager.validate(result["id"], result["digest"], False)
        self.assertEqual(error.exception.code, "preview_changed")

    def test_preview_source_provenance_index_cannot_be_replaced(self):
        result = self.create()
        directory = self.anchor / "updates/previews" / result["id"] / "source"
        index = directory / "RELEASE-GIT-INDEX.json"
        record = json.loads(index.read_text())
        record["commit"] = "f" * 40
        index.write_text(json.dumps(record))
        with self.assertRaises(preview.PreviewFailure) as error:
            self.manager.validate(result["id"], result["digest"], False)
        self.assertEqual(error.exception.code, "preview_changed")

    def test_advanced_second_confirmation_binds_actual_prepared_git_source_and_latest_upstream(self):
        checked = {"lastSuccess": {"components": [
            {"id": "llbot", "status": "available", "candidateVersion": "9.1.0", "candidateCommit": NEW}]}}
        def prepare(base, client, policy, lock, state, worktree, branch):
            git(base, "worktree", "add", "--quiet", "-b", branch, str(worktree), "HEAD", isolated=True)
            (worktree / "README.md").write_bytes(b"actual prepared source fixture\n")
            git(worktree, "add", "README.md", isolated=True)
            return {"stage": {"status": "ready"}}
        with patch.object(preview.manage, "load_configuration", return_value=({}, {})), \
                patch.object(preview.manage, "check", return_value=checked), \
                patch.object(preview.manage, "prepare", side_effect=prepare):
            result = self.manager.create("advanced")
            self.assertEqual(result["riskLevel"], "high")
            self.assertIsNone(result["ci"])
            self.assertEqual(result["files"], [{"path": "README.md", "change": "modified"}])
            with self.assertRaises(preview.PreviewFailure) as denied:
                self.manager.validate(result["id"], result["digest"], False)
            self.assertEqual(denied.exception.code, "advanced_confirmation_required")
            record = self.manager.validate(result["id"], result["digest"], True)
            self.manager.stage(record)
            self.assertEqual((self.transaction.source / "README.md").read_bytes(), b"actual prepared source fixture\n")
            checked["lastSuccess"]["components"][0]["candidateCommit"] = HEAD
            with self.assertRaises(preview.PreviewFailure) as stale:
                self.manager.validate(result["id"], result["digest"], True)
            self.assertEqual(stale.exception.code, "preview_changed")

    def test_consumed_preview_cannot_authorize_a_different_job(self):
        result = self.create()
        record = self.manager.validate(result["id"], result["digest"], False)
        self.manager.stage(record)
        self.transaction.job = "2" * 32
        with self.assertRaises(preview.PreviewFailure) as error:
            self.manager.validate(result["id"], result["digest"], False)
        self.assertEqual(error.exception.code, "preview_changed")


if __name__ == "__main__":
    unittest.main()
