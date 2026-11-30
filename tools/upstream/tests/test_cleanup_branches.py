"""Exercise real Git deletion leases and report migration with isolated remotes."""
from __future__ import annotations

import base64
import copy
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from urllib.parse import parse_qs, unquote, urlsplit
from unittest.mock import patch

from tools.upstream import cleanup_branches as cleanup
from tools.upstream import workflow


class GitFixture(unittest.TestCase):
    def setUp(self):
        event_environment = patch.dict(os.environ, {"GITHUB_ACTIONS": "false", "GITHUB_EVENT_NAME": ""})
        event_environment.start()
        self.addCleanup(event_environment.stop)
        self.temporary = tempfile.TemporaryDirectory(prefix="qpet-cleanup-test-")
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.repo, self.remote = self.directory / "source", self.directory / "remote.git"
        self.repo.mkdir()
        self.command("init", "-b", "main")
        self.command("config", "core.autocrlf", "false")
        (self.repo / "source.txt").write_text("base\n")
        workflow_path = self.repo / ".github/workflows/suite.yml"
        workflow_path.parent.mkdir(parents=True)
        workflow_path.write_text("name: Fixture\non: push\njobs: {}\n")
        workflow_path.with_name("retired.yml").write_text("name: Retired fixture\non: push\njobs: {}\n")
        self.command("add", ".")
        self.command("commit", "-m", "base")
        self.base = self.command("rev-parse", "HEAD")
        for name in ("protected", "open-pr"):
            self.command("branch", name)
        self.command("checkout", "-b", "merged")
        (self.repo / "source.txt").write_text("integrated\n")
        self.command("commit", "-am", "feature")
        self.merged = self.command("rev-parse", "HEAD")
        self.command("checkout", "main")
        self.command("merge", "--no-ff", "merged", "-m", "integrate")
        self.main = self.command("rev-parse", "HEAD")
        self.command("checkout", "-b", "unmerged")
        (self.repo / "private-work.txt").write_text("unmerged work\n")
        self.command("add", ".")
        self.command("commit", "-m", "unmerged")
        self.unmerged = self.command("rev-parse", "HEAD")
        self.command("checkout", "main")
        self.command("clone", "--bare", str(self.repo), str(self.remote))
        self.api = self
        self.repository = cleanup.REPOSITORY
        self.token = "isolated-test-token"
        self.policy = {"schemaVersion": 1, "repository": self.repository, "defaultBranch": "main",
                       "statusRef": workflow.STATUS_REF, "reportPath": workflow.STATUS_PATH,
                       "cleanupMergedBranches": True}
        self.protected = {"protected"}
        self.prs = [{"head": {"ref": "open-pr"}, "base": {"ref": "main"}}]
        self.calls, self.pushes = [], []
        self.advance_at_push = None
        self.advance_main = False
        self.late_pr = False
        self.late_protection = False
        self.main_reads = self.pr_reads = 0
        self.branch_pages = self.pr_pages = None
        self.before_notes_update = None
        self.before_notes_create = None

    def command(self, *args, root=None, data=None, extra_env=None, check=True, binary=False):
        env = os.environ.copy()
        env.update(GIT_AUTHOR_NAME="Q-PET test", GIT_AUTHOR_EMAIL="test@example.invalid",
                   GIT_COMMITTER_NAME="Q-PET test", GIT_COMMITTER_EMAIL="test@example.invalid")
        env.update(extra_env or {})
        value = subprocess.run(["git", "-C", str(root or self.repo), *args], input=data,
                               capture_output=True, text=not binary, env=env)
        if check and value.returncode:
            raise AssertionError(value.stderr)
        return (value.stdout if binary else value.stdout.strip()) if check else value

    def reference(self, name):
        result = self.command("rev-parse", "--verify", name, root=self.remote, check=False)
        if result.returncode:
            return None
        sha = result.stdout.strip()
        return {"ref": name, "object": {"sha": sha, "type": self.command("cat-file", "-t", sha, root=self.remote)}}

    def branch(self, name):
        reference = self.reference("refs/heads/" + name)
        return {"name": name, "commit": {"sha": reference["object"]["sha"]}, "protected": name in self.protected} if reference else None

    def create_tree(self, entries, base_tree=None):
        with tempfile.TemporaryDirectory() as directory:
            env = {"GIT_INDEX_FILE": str(Path(directory) / "index")}
            self.command("read-tree", base_tree or "--empty", root=self.remote, extra_env=env)
            for entry in entries:
                self.command("update-index", "--add", "--cacheinfo", entry["mode"], entry["sha"], entry["path"],
                             root=self.remote, extra_env=env)
            return self.command("write-tree", root=self.remote, extra_env=env)

    def create_commit(self, tree, parents, message="report"):
        args = ["commit-tree", tree]
        for parent in parents:
            args += ["-p", parent]
        sha = self.command(*args, data=message, root=self.remote)
        return {"sha": sha, "tree": {"sha": tree}, "parents": [{"sha": value} for value in parents]}

    def request(self, method, path, body=None, **kwargs):
        self.calls.append((method, path, copy.deepcopy(body)))
        parsed = urlsplit(path)
        query = parse_qs(parsed.query)
        if method == "GET" and parsed.path == "/branches":
            page = int(query["page"][0])
            if self.branch_pages is not None:
                return self.branch_pages[page - 1] if page <= len(self.branch_pages) else []
            names = self.command("for-each-ref", "--format=%(refname:short)", "refs/heads", root=self.remote).splitlines()
            return [self.branch(name) for name in names][100 * (page - 1):100 * page]
        if method == "GET" and parsed.path.startswith("/branches/"):
            name = unquote(parsed.path[len("/branches/"):])
            if self.late_protection and name == "merged":
                self.protected.add(name)
            return self.branch(name)
        if method == "GET" and parsed.path == "/pulls":
            self.pr_reads += 1
            page = int(query["page"][0])
            if self.pr_pages is not None:
                return self.pr_pages[page - 1] if page <= len(self.pr_pages) else []
            return self.prs + ([{"head": {"ref": "merged"}, "base": {"ref": "main"}}]
                               if self.late_pr and self.pr_reads > 1 else [])
        if method == "GET" and parsed.path.startswith("/git/ref/"):
            name = "refs/" + unquote(parsed.path[len("/git/ref/"):])
            if name == "refs/heads/main":
                self.main_reads += 1
                if self.advance_main and self.main_reads > 1:
                    self.command("update-ref", name, self.unmerged, root=self.remote)
            return self.reference(name)
        if method == "GET" and parsed.path.startswith("/git/commits/"):
            sha = parsed.path.removeprefix("/git/commits/")
            return {"sha": sha, "tree": {"sha": self.command("rev-parse", sha + "^{tree}", root=self.remote)},
                    "parents": [{"sha": parent} for parent in self.command("show", "-s", "--format=%P", sha, root=self.remote).split()]}
        if method == "GET" and parsed.path.startswith("/git/trees/"):
            sha = parsed.path.removeprefix("/git/trees/")
            entries = []
            for line in self.command("ls-tree", "-r", sha, root=self.remote).splitlines():
                details, name = line.split("\t", 1)
                mode, kind, blob = details.split()
                entries.append({"path": name, "mode": mode, "type": kind, "sha": blob})
            return {"sha": sha, "truncated": False, "tree": entries}
        if method == "GET" and parsed.path == "/contents/" + workflow.STATUS_PATH:
            ref = query["ref"][0]
            result = self.command("show", ref + ":" + workflow.STATUS_PATH, root=self.remote, check=False, binary=True)
            if result.returncode:
                if kwargs.get("missing"):
                    return None
                raise workflow.WorkflowError("GitHub API returned HTTP 404 for report content.")
            return {"encoding": "base64", "content": base64.b64encode(result.stdout).decode("ascii")}
        if method == "POST" and path == "/git/blobs":
            # GitHub stores the supplied UTF-8 bytes, not the host platform's
            # text-mode newline or locale conversion.
            identity = self.command("hash-object", "-w", "--stdin", data=body["content"].encode("utf-8"),
                                    root=self.remote, binary=True)
            return {"sha": identity.decode("ascii").strip()}
        if method == "POST" and path == "/git/trees":
            return {"sha": self.create_tree(body["tree"], body.get("base_tree"))}
        if method == "POST" and path == "/git/commits":
            return self.create_commit(body["tree"], body["parents"], body["message"])
        if method == "POST" and path == "/git/refs":
            if self.before_notes_create:
                callback, self.before_notes_create = self.before_notes_create, None
                callback(body)
            result = self.command("update-ref", body["ref"], body["sha"], "0" * 40, root=self.remote, check=False)
            if result.returncode:
                raise workflow.WorkflowError("GitHub API returned HTTP 422 for an existing notes ref.")
            return self.reference(body["ref"])
        if method == "PATCH" and path == "/git/refs/notes/qpet-upstream-status":
            self.assertFalse(body["force"])
            if self.before_notes_update:
                callback, self.before_notes_update = self.before_notes_update, None
                callback(body)
            old = self.reference(workflow.STATUS_REF)["object"]["sha"]
            if self.command("merge-base", "--is-ancestor", old, body["sha"], root=self.remote, check=False).returncode:
                raise workflow.WorkflowError("GitHub refused a non-fast-forward notes update.")
            self.command("update-ref", workflow.STATUS_REF, body["sha"], old, root=self.remote)
            return self.reference(workflow.STATUS_REF)
        raise AssertionError((method, path, body))

    def run_cleanup(self, **kwargs):
        actual_git = cleanup.git
        def isolated_git(root, *args, token=""):
            args = list(args)
            if args[0] == "push":
                self.pushes.append(args[:])
                if self.advance_at_push:
                    name, sha = self.advance_at_push
                    self.command("update-ref", "refs/heads/" + name, sha, root=self.remote)
                    self.advance_at_push = None
            args = [str(self.remote) if value == "https://github.com/" + self.repository + ".git" else value for value in args]
            return actual_git(root, *args, token=token)
        with patch.object(cleanup, "git", side_effect=isolated_git):
            return cleanup.cleanup(self.repo, self.api, self.policy, **kwargs)

    def confirmation(self, names=("merged",), *, main=None, heads=None):
        heads = heads or {}
        return {"schemaVersion": 1, "repository": self.repository, "defaultBranch": "main",
                "mainCommit": main or self.main, "archiveDate": "2026-11-30", "branches": [
                    {"name": name, "sha": heads.get(name, self.branch(name)["commit"]["sha"]),
                     "archiveTag": "archive/2026-11-30/" + name} for name in names]}

    def confirmed_cleanup(self, *, plan=None, seed_archives=True, **kwargs):
        plan = plan or self.confirmation()
        if seed_archives:
            for item in plan["branches"]:
                self.command("update-ref", "refs/tags/" + item["archiveTag"], item["sha"], "0" * 40, root=self.remote)
        return self.run_cleanup(confirmation=plan, confirmation_sha256=cleanup.plan_digest(plan), **kwargs)

    def create_legacy(self, extra_source=False):
        self.command("checkout", "-b", workflow.LEGACY_STATUS_BRANCH, "main")
        path = self.repo / workflow.STATUS_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        report = {"schemaVersion": 1, "lastAttempt": {"status": "failed", "error": "Retain the earlier failure"},
                  "lastSuccess": {"components": [{"id": "llbot", "version": "9.0.8"}]}}
        path.write_text(json.dumps(report), encoding="utf-8")
        if extra_source:
            (self.repo / "source.txt").write_text("unique unmerged code\n")
        self.command("add", ".")
        self.command("commit", "-m", "legacy report")
        sha = self.command("rev-parse", "HEAD")
        self.command("push", str(self.remote), "HEAD:refs/heads/" + workflow.LEGACY_STATUS_BRANCH)
        self.command("checkout", "main")
        return sha, report


class BranchCleanupTests(GitFixture):
    def test_repository_policy_never_writes_remote_refs_on_automatic_events(self):
        # Retain PR #13's real-policy safety regression while enforcing #14's
        # explicit confirmation protocol even when maintenance is enabled.
        policy_path = Path(__file__).resolve().parents[3] / "deploy/upstream-policy.json"
        self.policy = json.loads(policy_path.read_text(encoding="utf-8"))
        plan = self.confirmation()
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "workflow_run"}):
            for mode in ("apply", "archive"):
                with self.subTest(mode=mode), self.assertRaisesRegex(workflow.WorkflowError, "Automatic events"):
                    self.run_cleanup(**{mode: True}, confirmation=plan,
                                     confirmation_sha256=cleanup.plan_digest(plan))
        self.assertEqual(self.branch("merged")["commit"]["sha"], self.merged)
        self.assertFalse(self.calls, "Automatic cleanup must not make remote write/API requests")
        self.assertFalse(self.pushes, "Automatic cleanup must not write remote refs")

    def test_repository_policy_never_authorizes_automatic_remote_writes(self):
        # Manual archive/confirmation remains available under the repository's
        # policy, while automatic events never receive write authority.
        policy_path = Path(__file__).resolve().parents[3] / "deploy/upstream-policy.json"
        self.policy = json.loads(policy_path.read_text(encoding="utf-8"))
        plan = self.confirmation()
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "push"}), \
                self.assertRaisesRegex(workflow.WorkflowError, "Automatic events"):
            self.run_cleanup(apply=True, confirmation=plan, confirmation_sha256=cleanup.plan_digest(plan))
        self.assertEqual(self.branch("merged")["commit"]["sha"], self.merged)
        self.assertFalse(self.calls)
        self.assertFalse(self.pushes)

    def test_apply_without_reviewed_plan_must_not_delete_any_branch(self):
        with self.assertRaisesRegex(workflow.WorkflowError, "confirmation"):
            self.run_cleanup(apply=True)
        self.assertIsNotNone(self.branch("merged"))
        self.assertFalse(self.pushes)

    def test_automatic_events_cannot_archive_or_delete_even_with_a_valid_confirmation(self):
        plan = self.confirmation()
        for event in ("push", "pull_request_target", "workflow_run", "schedule", ""):
            for mode in ("apply", "archive"):
                with self.subTest(event=event, mode=mode), patch.dict(os.environ, {
                    "GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": event
                }), self.assertRaisesRegex(workflow.WorkflowError, "Automatic events"):
                    self.run_cleanup(**{mode: True}, confirmation=plan, confirmation_sha256=cleanup.plan_digest(plan))
        self.assertIsNotNone(self.branch("merged"))
        self.assertFalse(self.pushes)
        self.assertFalse(self.calls)

    def test_read_only_plan_contains_exact_heads_archive_tags_and_stable_digest(self):
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "push"}):
            report = self.run_cleanup()
        plan = report["confirmationPlan"]
        self.assertEqual(plan["mainCommit"], self.main)
        self.assertEqual(plan["branches"], [{"name": "merged", "sha": self.merged,
            "archiveTag": "archive/" + plan["archiveDate"] + "/merged"}])
        self.assertEqual(report["confirmationSha256"], cleanup.plan_digest(plan))
        self.assertTrue(all(method == "GET" for method, _, _ in self.calls))
        self.assertFalse(self.pushes)

    def test_changed_confirmation_hash_is_rejected_before_any_remote_operation(self):
        plan = self.confirmation()
        digest = cleanup.plan_digest(plan)
        plan["branches"][0]["sha"] = self.base
        with self.assertRaisesRegex(workflow.WorkflowError, "SHA-256"):
            self.run_cleanup(apply=True, confirmation=plan, confirmation_sha256=digest)
        self.assertFalse(self.calls)
        self.assertFalse(self.pushes)

    def test_apply_requires_preexisting_archives_for_the_whole_batch(self):
        self.command("update-ref", "refs/heads/second", self.base, root=self.remote)
        plan = self.confirmation(("merged", "second"))
        item = plan["branches"][0]
        self.command("update-ref", "refs/tags/" + item["archiveTag"], item["sha"], root=self.remote)
        with self.assertRaisesRegex(workflow.WorkflowError, "first have its exact archive tag"):
            self.confirmed_cleanup(apply=True, plan=plan, seed_archives=False)
        self.assertIsNotNone(self.branch("merged"))
        self.assertIsNotNone(self.branch("second"))
        self.assertFalse(self.pushes)
        self.assertTrue(all(method == "GET" for method, _, _ in self.calls))

    def test_mismatched_existing_archive_is_never_overwritten(self):
        plan = self.confirmation()
        tag = "refs/tags/" + plan["branches"][0]["archiveTag"]
        self.command("update-ref", tag, self.base, root=self.remote)
        for mode in ("archive", "apply"):
            with self.subTest(mode=mode), self.assertRaisesRegex(workflow.WorkflowError, "differs"):
                self.confirmed_cleanup(**{mode: True}, plan=plan, seed_archives=False)
        self.assertEqual(self.reference(tag)["object"]["sha"], self.base)
        self.assertIsNotNone(self.branch("merged"))
        self.assertFalse(self.pushes)
        self.assertTrue(all(method == "GET" for method, _, _ in self.calls))

    def test_archive_creation_requires_readback_and_never_deletes(self):
        request = self.request
        def silently_not_created(method, path, body=None, **kwargs):
            if method == "POST" and path == "/git/refs":
                return {"ref": body["ref"], "object": {"sha": body["sha"], "type": "commit"}}
            return request(method, path, body, **kwargs)
        with patch.object(self, "request", side_effect=silently_not_created), self.assertRaisesRegex(workflow.WorkflowError, "read back"):
            self.confirmed_cleanup(archive=True, seed_archives=False)
        self.assertIsNotNone(self.branch("merged"))
        self.assertFalse(self.pushes)

    def test_concurrent_tag_creation_is_rejected_without_overwriting(self):
        plan = self.confirmation()
        tag = "refs/tags/" + plan["branches"][0]["archiveTag"]
        self.before_notes_create = lambda body: self.command("update-ref", tag, self.base, root=self.remote)
        with self.assertRaises(workflow.WorkflowError):
            self.confirmed_cleanup(archive=True, plan=plan, seed_archives=False)
        self.assertEqual(self.reference(tag)["object"]["sha"], self.base)
        self.assertFalse(self.pushes)

    def test_invalid_confirmation_cannot_select_main_release_tags_or_duplicate_branches(self):
        changes = (
            lambda plan: plan["branches"][0].update(name="main", archiveTag="archive/2026-11-30/main"),
            lambda plan: plan["branches"][0].update(archiveTag="q-pet-suite-2026.11.30-release"),
            lambda plan: plan["branches"].append(copy.deepcopy(plan["branches"][0])),
            lambda plan: plan.update(archiveDate="2026-99-99"),
            lambda plan: plan.update(repository="another/project"),
        )
        for change in changes:
            plan = self.confirmation()
            change(plan)
            with self.subTest(plan=plan), self.assertRaises(workflow.WorkflowError):
                self.confirmed_cleanup(apply=True, plan=plan, seed_archives=False)
        self.assertFalse(self.pushes)
        self.assertFalse(self.calls)

    def test_confirmation_file_rejects_duplicate_keys_and_unbounded_input(self):
        path = self.directory / "confirmation.json"
        path.write_text('{"mainCommit":"one","mainCommit":"two"}')
        with self.assertRaisesRegex(workflow.WorkflowError, "duplicate JSON keys"):
            cleanup.read_plan(path)
        path.write_bytes(b" " * (cleanup.MAX_PLAN_BYTES + 1))
        with self.assertRaisesRegex(workflow.WorkflowError, "size limit"):
            cleanup.read_plan(path)

    def test_blocked_batch_never_deletes_an_earlier_eligible_branch(self):
        plan = self.confirmation(("merged", "unmerged"))
        result = self.confirmed_cleanup(apply=True, plan=plan, seed_archives=False)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["branches"][1]["status"], "kept_unmerged")
        self.assertIsNotNone(self.branch("merged"))
        self.assertFalse(self.pushes)

    def test_matching_existing_archive_is_read_without_recreation(self):
        plan = self.confirmation()
        result = self.confirmed_cleanup(archive=True, plan=plan)
        self.assertEqual(result["branches"][0]["status"], "archived")
        self.assertTrue(all(method == "GET" for method, _, _ in self.calls))
        self.assertFalse(self.pushes)

    def test_archive_changed_after_preflight_stops_deletion(self):
        plan = self.confirmation()
        request = self.request
        archive_reads = 0
        def replace_archive(method, path, body=None, **kwargs):
            nonlocal archive_reads
            if method == "GET" and path.startswith("/git/ref/tags/"):
                archive_reads += 1
                if archive_reads == 2:
                    self.command("update-ref", "refs/tags/" + plan["branches"][0]["archiveTag"], self.base, root=self.remote)
            return request(method, path, body, **kwargs)
        with patch.object(self, "request", side_effect=replace_archive), self.assertRaisesRegex(workflow.WorkflowError, "differs"):
            self.confirmed_cleanup(apply=True, plan=plan)
        self.assertIsNotNone(self.branch("merged"))
        self.assertFalse(self.pushes)

    def test_failed_lease_stops_remaining_batch_and_preserves_archive(self):
        self.command("update-ref", "refs/heads/second", self.base, root=self.remote)
        plan = self.confirmation(("merged", "second"))
        self.advance_at_push = ("merged", self.unmerged)
        result = self.confirmed_cleanup(apply=True, plan=plan)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["branches"][0]["status"], "kept_head_changed")
        self.assertEqual(self.branch("second")["commit"]["sha"], self.base)
        self.assertEqual(self.reference("refs/tags/" + plan["branches"][0]["archiveTag"])["object"]["sha"], self.merged)
        self.assertEqual(len(self.pushes), 1)

    def test_cli_apply_without_confirmation_exits_nonzero_without_api_calls(self):
        with patch.object(cleanup, "policy_at", return_value=self.policy), patch.object(cleanup, "GitHub", return_value=self.api), \
                patch("sys.argv", ["cleanup_branches.py", "--repo", str(self.repo), "--apply"]):
            self.assertEqual(cleanup.main(), 1)
        self.assertFalse(self.calls)
        self.assertFalse(self.pushes)

    def test_dry_run_and_apply_keep_main_unmerged_protected_and_open_pr_branches(self):
        plan = self.run_cleanup()
        self.assertEqual({row["name"]: row["status"] for row in plan["branches"]},
                         {"main": "kept_main", "merged": "eligible", "open-pr": "kept_open_pr",
                          "protected": "kept_protected", "unmerged": "kept_unmerged"})
        self.assertFalse(self.pushes)
        confirmation = plan["confirmationPlan"]
        archived = self.confirmed_cleanup(plan=confirmation, archive=True, seed_archives=False)
        self.assertEqual(archived["branches"][0]["status"], "archived")
        item = confirmation["branches"][0]
        self.assertEqual(self.reference("refs/tags/" + item["archiveTag"])["object"]["sha"], self.merged)
        result = self.confirmed_cleanup(plan=confirmation, apply=True, seed_archives=False)
        self.assertEqual({row["name"]: row["status"] for row in result["branches"]}["merged"], "deleted")
        self.assertIsNone(self.branch("merged"))
        self.assertEqual(self.branch("main")["commit"]["sha"], self.main)
        self.assertEqual(len(self.pushes), 1)
        self.assertIn("--force-with-lease=refs/heads/merged:" + self.merged, self.pushes[0])
        self.assertNotIn(self.token, " ".join(self.pushes[0]))

    def test_concurrent_push_is_preserved_by_a_real_git_deletion_lease(self):
        self.advance_at_push = ("merged", self.unmerged)
        result = self.confirmed_cleanup(apply=True)
        self.assertEqual({row["name"]: row["status"] for row in result["branches"]}["merged"], "kept_head_changed")
        self.assertEqual(self.branch("merged")["commit"]["sha"], self.unmerged)
        self.assertEqual(len(self.pushes), 1)

    def test_main_advance_open_pr_and_new_protection_stop_deletion(self):
        for field, expected in (("advance_main", "kept_main_changed"), ("late_pr", "kept_open_pr"), ("late_protection", "kept_protected")):
            with self.subTest(field=field):
                self.main_reads = self.pr_reads = 0
                self.protected = {"protected"}
                self.command("update-ref", "refs/heads/main", self.main, root=self.remote)
                setattr(self, field, True)
                result = self.confirmed_cleanup(apply=True, seed_archives=field == "advance_main")
                self.assertEqual({row["name"]: row["status"] for row in result["branches"]}["merged"], expected)
                self.assertIsNotNone(self.branch("merged"))
                self.assertFalse(self.pushes)
                setattr(self, field, False)

    def test_selected_branch_requires_exact_main_and_head(self):
        result = self.confirmed_cleanup(apply=True, plan=self.confirmation(heads={"merged": self.base}))
        self.assertEqual(result["branches"][0]["status"], "kept_head_changed")
        result = self.confirmed_cleanup(apply=True, plan=self.confirmation(main=self.base), seed_archives=False)
        self.assertEqual(result["branches"][0]["status"], "kept_main_changed")
        self.assertFalse(self.pushes)

    def test_complete_pagination_includes_later_open_pr_and_branch_pages(self):
        self.branch_pages = [[{"name": "branch/" + str(index), "protected": False, "commit": {"sha": self.base}} for index in range(100)],
                             [{"name": "last", "protected": False, "commit": {"sha": self.base}}]]
        self.pr_pages = [[{"head": {"ref": "foreign/" + str(index)}, "base": {"ref": "main"}} for index in range(100)],
                         [{"head": {"ref": "last"}, "base": {"ref": "main"}}]]
        result = self.run_cleanup()
        self.assertEqual(len(result["branches"]), 101)
        self.assertEqual(result["branches"][-1]["status"], "kept_open_pr")


class ReportNotesTests(GitFixture):
    def non_report_entries(self, commit):
        return [line for line in self.command("ls-tree", "-r", commit, root=self.remote).splitlines()
                if line.split("\t", 1)[1] != workflow.STATUS_PATH]

    def advance_main_snapshot(self, name):
        directory = self.repo / ".github/workflows"
        (directory / "suite.yml").write_text("name: " + name + "\non: push\njobs: {}\n")
        (directory / "retired.yml").unlink(missing_ok=True)
        (directory / "current.yml").write_text("name: Current fixture\non: push\njobs: {}\n")
        (self.repo / "source.txt").write_text(name + "\n")
        (self.repo / "run.sh").write_text("#!/bin/sh\necho trusted-main\n")
        self.command("add", ".")
        self.command("update-index", "--chmod=+x", "run.sh")
        self.command("commit", "-m", name)
        self.main = self.command("rev-parse", "HEAD")
        self.command("push", str(self.remote), "HEAD:refs/heads/main")

    def test_report_overlay_preserves_main_and_appends_without_force(self):
        report = {"schemaVersion": 1, "lastAttempt": {"status": "ok"}}
        first = workflow.publish_report(self.api, self.policy, report)
        report["lastAttempt"]["status"] = "failed"
        second = workflow.publish_report(self.api, self.policy, report)
        self.assertEqual(workflow.report_at(self.api, self.policy), report)
        self.assertEqual(self.command("show", "-s", "--format=%P", first, root=self.remote), "")
        self.assertEqual(self.command("show", "-s", "--format=%P", second, root=self.remote), first)
        self.assertEqual(self.non_report_entries(first), self.non_report_entries(self.main))
        self.assertEqual(self.non_report_entries(second), self.non_report_entries(self.main))
        self.assertEqual(self.command("diff-tree", "--no-commit-id", "--name-only", "-r", self.main, second, root=self.remote), workflow.STATUS_PATH)
        trees = [body for method, path, body in self.calls if (method, path) == ("POST", "/git/trees")]
        self.assertEqual([body["base_tree"] for body in trees],
                         [self.command("rev-parse", self.main + "^{tree}", root=self.remote)] * 2)
        self.assertEqual(self.branch("main")["commit"]["sha"], self.main)
        self.assertFalse(any(path.startswith("/git/refs/heads/") or (method == "PUT" and path.startswith("/contents/")) for method, path, _ in self.calls))

    def test_legacy_migration_preserves_history_but_never_authorizes_unmerged_branch_deletion(self):
        old, report = self.create_legacy()
        self.advance_main_snapshot("Reviewed main before report migration")
        self.assertEqual(workflow.report_at(self.api, self.policy), report)
        plan = self.run_cleanup(selected=workflow.LEGACY_STATUS_BRANCH, expected_head=old, expected_main=self.main)
        self.assertEqual(plan["branches"][0]["status"], "kept_unmerged")
        self.assertIsNone(self.reference(workflow.STATUS_REF))
        workflow.migrate_legacy_report(self.api, self.policy, old)
        result = self.confirmed_cleanup(apply=True, plan=self.confirmation((workflow.LEGACY_STATUS_BRANCH,)), seed_archives=False)
        self.assertEqual(result["branches"][0]["status"], "kept_unmerged")
        self.assertIsNotNone(self.branch(workflow.LEGACY_STATUS_BRANCH))
        self.assertFalse(self.pushes)
        notes = self.reference(workflow.STATUS_REF)["object"]["sha"]
        self.assertEqual(self.command("show", "-s", "--format=%P", notes, root=self.remote), old)
        original = self.non_report_entries(self.main)
        self.assertTrue(any(line.endswith("\t.github/workflows/suite.yml") for line in original))
        self.assertNotEqual(self.non_report_entries(old), original)
        self.assertEqual(self.non_report_entries(notes), original)
        self.assertEqual(self.command("diff-tree", "--no-commit-id", "--name-only", "-r", self.main, notes, root=self.remote), workflow.STATUS_PATH)
        self.assertEqual(workflow.report_at(self.api, self.policy), report)
        self.assertEqual(self.command("merge-base", "--is-ancestor", old, notes, root=self.remote, check=False).returncode, 0)
        updated_report = {**report, "lastAttempt": {"status": "ok"}}
        updated = workflow.publish_report(self.api, self.policy, updated_report)
        self.assertEqual(self.command("show", "-s", "--format=%P", updated, root=self.remote), notes)
        self.assertEqual(self.non_report_entries(updated), original)
        self.assertEqual(self.command("diff-tree", "--no-commit-id", "--name-only", "-r", notes, updated, root=self.remote), workflow.STATUS_PATH)
        self.assertEqual(workflow.report_at(self.api, self.policy), updated_report)
        trees = [body for method, path, body in self.calls if (method, path) == ("POST", "/git/trees")]
        self.assertEqual([body["base_tree"] for body in trees],
                         [self.command("rev-parse", self.main + "^{tree}", root=self.remote)] * 2)
        self.assertEqual(self.branch("main")["commit"]["sha"], self.main)

    def test_notes_refresh_uses_current_main_after_legacy_and_old_source_refs_are_deleted(self):
        legacy, report = self.create_legacy()
        first = workflow.publish_report(self.api, self.policy, report)
        historical = self.non_report_entries(first)
        for name in self.command("for-each-ref", "--format=%(refname)", "refs/heads", root=self.remote).splitlines():
            if name != "refs/heads/main":
                self.command("update-ref", "-d", name, root=self.remote)
        self.advance_main_snapshot("Reviewed main after legacy branch cleanup")
        self.calls.clear()
        updated_report = {**report, "lastAttempt": {"status": "ok"}}
        updated = workflow.publish_report(self.api, self.policy, updated_report)
        self.assertEqual(self.command("for-each-ref", "--format=%(refname)", "refs/heads", root=self.remote), "refs/heads/main")
        self.assertEqual(self.command("show", "-s", "--format=%P", updated, root=self.remote), first)
        self.assertEqual(self.command("merge-base", "--is-ancestor", legacy, updated, root=self.remote, check=False).returncode, 0)
        self.assertEqual(self.non_report_entries(first), historical)
        self.assertNotEqual(historical, self.non_report_entries(updated))
        self.assertEqual(self.non_report_entries(updated), self.non_report_entries(self.main))
        self.assertTrue(any(line.startswith("100755 ") and line.endswith("\trun.sh") for line in self.non_report_entries(updated)))
        self.assertEqual(self.command("diff-tree", "--no-commit-id", "--name-only", "-r", self.main, updated, root=self.remote), workflow.STATUS_PATH)
        self.assertEqual(workflow.report_at(self.api, self.policy), updated_report)
        self.assertFalse(any(method != "GET" and path.startswith("/git/refs/heads/") for method, path, _ in self.calls))

    def test_main_advance_before_notes_write_keeps_both_histories_unchanged(self):
        report = {"schemaVersion": 1, "lastAttempt": {"status": "ok"}}
        first = workflow.publish_report(self.api, self.policy, report)
        self.main_reads = 0
        self.advance_main = True
        self.calls.clear()
        with self.assertRaisesRegex(workflow.WorkflowError, "main branch changed"):
            workflow.publish_report(self.api, self.policy, {**report, "lastAttempt": {"status": "failed"}})
        self.assertEqual(self.reference(workflow.STATUS_REF)["object"]["sha"], first)
        self.assertEqual(self.branch("main")["commit"]["sha"], self.unmerged)
        self.assertEqual(workflow.report_at(self.api, self.policy), report)
        self.assertFalse(any(method in {"POST", "PATCH"} and path.startswith("/git/refs") for method, path, _ in self.calls))

    def test_legacy_branch_with_unique_source_is_never_deleted_or_silently_archived(self):
        old, _ = self.create_legacy(extra_source=True)
        result = self.confirmed_cleanup(apply=True, plan=self.confirmation((workflow.LEGACY_STATUS_BRANCH,)), seed_archives=False)
        self.assertEqual(result["branches"][0]["status"], "kept_unmerged")
        self.assertEqual(self.branch(workflow.LEGACY_STATUS_BRANCH)["commit"]["sha"], old)
        self.assertIsNone(self.reference(workflow.STATUS_REF))
        self.assertFalse(self.pushes)

    def test_existing_notes_that_do_not_preserve_legacy_history_keep_legacy_branch(self):
        workflow.publish_report(self.api, self.policy, {"schemaVersion": 1, "lastAttempt": {"status": "ok"}})
        old, _ = self.create_legacy()
        result = self.confirmed_cleanup(apply=True, plan=self.confirmation((workflow.LEGACY_STATUS_BRANCH,)), seed_archives=False)
        self.assertEqual(result["branches"][0]["status"], "kept_unmerged")
        self.assertIsNotNone(self.branch(workflow.LEGACY_STATUS_BRANCH))

    def test_concurrent_notes_writer_cannot_be_overwritten(self):
        report = {"schemaVersion": 1, "lastAttempt": {"status": "ok"}}
        first = workflow.publish_report(self.api, self.policy, report)
        competing = None
        def race(body):
            nonlocal competing
            tree = self.command("rev-parse", first + "^{tree}", root=self.remote)
            competing = self.create_commit(tree, [first], "concurrent report")["sha"]
            self.command("update-ref", workflow.STATUS_REF, competing, first, root=self.remote)
        self.before_notes_update = race
        with self.assertRaisesRegex(workflow.WorkflowError, "non-fast-forward"):
            workflow.publish_report(self.api, self.policy, {"schemaVersion": 1, "lastAttempt": {"status": "failed"}})
        self.assertEqual(self.reference(workflow.STATUS_REF)["object"]["sha"], competing)

    def test_report_redirection_and_broken_notes_never_fall_back_to_legacy(self):
        self.create_legacy()
        for value in ({"statusBranch": "automation/other"}, {"statusRef": "refs/heads/main"}, {"reportPath": "source.txt"}):
            with self.subTest(value=value), self.assertRaises(workflow.WorkflowError):
                workflow.report_at(self.api, {**self.policy, **value})
        blob = self.command("hash-object", "-w", "--stdin", data="not a commit", root=self.remote)
        self.command("update-ref", workflow.STATUS_REF, blob, root=self.remote)
        with self.assertRaises(workflow.WorkflowError):
            workflow.report_at(self.api, self.policy)

    def test_existing_legacy_head_must_match_migration_lease(self):
        old, _ = self.create_legacy()
        self.command("update-ref", "refs/heads/" + workflow.LEGACY_STATUS_BRANCH, self.unmerged, root=self.remote)
        with self.assertRaisesRegex(workflow.WorkflowError, "changed before migration"):
            workflow.migrate_legacy_report(self.api, self.policy, old)
        self.assertIsNone(self.reference(workflow.STATUS_REF))
        self.assertFalse(self.pushes)


if __name__ == "__main__":
    unittest.main()
