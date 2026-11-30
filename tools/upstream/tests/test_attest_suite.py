"""Trusted CI attestation uses GitHub metadata; all writes are isolated fixtures."""
from __future__ import annotations

import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import attest_suite as attest
import stable_release as stable
from upstream_lib import Blocked, git_blob_sha
from workflow import WorkflowError

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = (ROOT / ".github/workflows/suite.yml").read_bytes()


class Fixture:
    def __init__(self):
        self.base, self.head, self.merge, self.tree = (letter * 40 for letter in "abcd")
        self.run = {"id": 91, "run_attempt": 1, "workflow_id": 17, "path": stable.WORKFLOW,
                    "head_sha": self.head, "head_branch": "feature/update", "event": "pull_request",
                    "repository": {"full_name": stable.PROJECT}, "head_repository": {"full_name": stable.PROJECT},
                    "status": "completed", "conclusion": "success", "pull_requests": []}
        self.pr = {"number": 7, "state": "open", "draft": False, "mergeable": True, "merge_commit_sha": self.merge,
                   "base": {"ref": "main", "sha": self.base, "repo": {"full_name": stable.PROJECT}},
                   "head": {"ref": "feature/update", "sha": self.head, "repo": {"full_name": stable.PROJECT}}}
        self.associated = [self.pr]
        self.runs = [self.run]
        self.blobs = {self.base: git_blob_sha(WORKFLOW), self.head: git_blob_sha(WORKFLOW)}
        self.ancestor = self.base
        self.merge_tree = self.tree
        self.merge_parents = [self.base, self.head]
        self.ref_merge = self.merge
        self.jobs = [{"name": name, "run_id": 91, "run_attempt": 1, "head_sha": self.head,
                      "status": "completed", "conclusion": "success", "steps": [
                          {"name": step, "status": "completed", "conclusion": "success"}
                          for step in (*steps, attest.binding_step(self.base, self.head), attest.checkout_step(WORKFLOW))]}
                     for name, steps in stable.REQUIRED_JOBS.items()]
        self.calls, self.writes, self.after_read, self.after_write = [], [], None, None

    def request(self, method, path, body=None):
        self.calls.append((method, path))
        if method == "POST":
            self.writes.append((path, copy.deepcopy(body)))
            if self.after_write: self.after_write(path, body)
            return {"state": body["state"], "context": body["context"]}
        if path == "": value = {"full_name": stable.PROJECT, "default_branch": "main"}
        elif path == "/git/ref/heads/main": value = {"object": {"sha": self.base}}
        elif path == "/actions/workflows/suite.yml": value = {"id": 17, "path": stable.WORKFLOW}
        elif path == "/actions/runs/91": value = self.run
        elif path.startswith("/actions/workflows/suite.yml/runs?"): value = {"workflow_runs": self.runs, "total_count": len(self.runs)}
        elif path.startswith("/commits/") and "/pulls?" in path: value = self.associated
        elif path == "/pulls/7": value = self.pr
        elif path == "/git/ref/pull/7/merge": value = {"object": {"sha": self.ref_merge}}
        elif path == "/git/commits/" + self.head: value = {"sha": self.head, "tree": {"sha": self.tree}}
        elif path == "/git/commits/" + self.base: value = {"sha": self.base, "tree": {"sha": "e" * 40}}
        elif path == "/git/commits/" + self.merge:
            value = {"sha": self.merge, "tree": {"sha": self.merge_tree}, "parents": [{"sha": item} for item in self.merge_parents]}
        elif path.startswith("/git/commits/"):
            value = {"sha": path.rsplit("/", 1)[1], "tree": {"sha": "0" * 40}, "parents": []}
        elif path.startswith("/compare/"): value = {"status": "ahead", "base_commit": {"sha": self.base}, "merge_base_commit": {"sha": self.ancestor}}
        elif path.startswith("/git/trees/"):
            entries = {
                "e" * 40: {"path": ".github", "mode": "040000", "type": "tree", "sha": "f" * 40},
                "f" * 40: {"path": "workflows", "mode": "040000", "type": "tree", "sha": "1" * 40},
                "1" * 40: {"path": "suite.yml", "mode": "100644", "type": "blob", "sha": self.blobs["a" * 40]},
                self.tree: {"path": ".github", "mode": "040000", "type": "tree", "sha": "2" * 40},
                "2" * 40: {"path": "workflows", "mode": "040000", "type": "tree", "sha": "3" * 40},
                "3" * 40: {"path": "suite.yml", "mode": "100644", "type": "blob", "sha": self.blobs[self.head]},
            }
            value = {"sha": path.rsplit("/", 1)[1], "tree": [entries[path.rsplit("/", 1)[1]]], "truncated": False}
        elif path == "/actions/runs/91/attempts/1/jobs?per_page=100&page=1": value = {"jobs": self.jobs, "total_count": len(self.jobs)}
        else: raise AssertionError(path)
        result = copy.deepcopy(value)
        if self.after_read: self.after_read(path)
        return result


class AttestationTests(unittest.TestCase):
    def run_gate(self, fixture):
        return attest.attest(fixture, 91, "a" * 40, WORKFLOW)

    def test_empty_run_pr_array_uses_unique_current_commit_pr_and_signs_identical_trees(self):
        api = Fixture()
        result = self.run_gate(api)
        self.assertEqual(result["state"], "success")
        self.assertEqual([(path, body["state"]) for path, body in api.writes], [
            ("/statuses/" + api.head, "pending"), ("/statuses/" + api.merge, "pending"),
            ("/statuses/" + api.head, "success"), ("/statuses/" + api.merge, "success")])
        self.assertTrue(all(body["context"] == "qpet/upstream-integration" for _, body in api.writes))
        self.assertFalse(any(any(term in path for term in ("artifacts", "logs", "cache")) for _, path in api.calls))

    def test_rejects_fork_untrusted_event_workflow_stale_run_and_changed_controller_before_writing(self):
        for kind in ("fork", "event", "workflow", "path", "latest", "latest-other-branch", "controller", "pr-fork", "head", "ambiguous", "base"):
            with self.subTest(kind=kind):
                api = Fixture()
                if kind == "fork": api.run["head_repository"]["full_name"] = "other/fork"
                elif kind == "event": api.run["event"] = "pull_request_target"
                elif kind == "workflow": api.run["workflow_id"] = 18
                elif kind == "path": api.run["path"] = ".github/workflows/untrusted.yml"
                elif kind == "latest": api.runs.append({**api.run, "id": 92})
                elif kind == "latest-other-branch": api.runs.append({**api.run, "id": 92, "head_branch": "another-branch", "conclusion": "failure"})
                elif kind == "controller": api.base = "e" * 40
                elif kind == "pr-fork": api.pr["head"]["repo"]["full_name"] = "other/fork"
                elif kind == "head": api.pr["head"]["sha"] = "e" * 40
                elif kind == "ambiguous": api.associated.append({**api.pr, "number": 8})
                else: api.pr["base"]["sha"] = "e" * 40
                with self.assertRaises(Blocked): self.run_gate(api)
                self.assertFalse(api.writes)

    def test_requires_main_ancestry_exact_merge_parents_ref_and_tree(self):
        for kind in ("ancestor", "tree", "parents", "merge-ref", "mergeable"):
            with self.subTest(kind=kind):
                api = Fixture()
                if kind == "ancestor": api.ancestor = "e" * 40
                elif kind == "tree": api.merge_tree = "e" * 40
                elif kind == "parents": api.merge_parents.reverse()
                elif kind == "merge-ref": api.ref_merge = "e" * 40
                else: api.pr["mergeable"] = None
                with self.assertRaises(Blocked): self.run_gate(api)
                self.assertTrue(api.writes)
                self.assertFalse(any(body["state"] == "success" for _, body in api.writes))

    def test_all_real_jobs_key_steps_original_base_and_checkout_binding_are_required(self):
        for kind in ("missing-job", "skipped-job", "failed-step", "missing-binding", "old-base", "wrong-head", "checkout-skipped", "old-attempt", "workflow-blob"):
            with self.subTest(kind=kind):
                api = Fixture()
                if kind == "missing-job": api.jobs.pop()
                elif kind == "skipped-job": api.jobs[-1]["conclusion"] = "skipped"
                elif kind == "failed-step": api.jobs[-1]["steps"][0]["conclusion"] = "failure"
                elif kind == "missing-binding": api.jobs[-1]["steps"].pop(-2)
                elif kind == "old-base": api.jobs[-1]["steps"][-2]["name"] = attest.binding_step("e" * 40, api.head)
                elif kind == "wrong-head": api.jobs[-1]["steps"][-2]["name"] = attest.binding_step(api.base, "e" * 40)
                elif kind == "checkout-skipped": api.jobs[-1]["steps"][-1]["conclusion"] = "skipped"
                elif kind == "old-attempt": api.jobs[-1]["run_attempt"] = 2
                else: api.blobs[api.head] = "e" * 40
                result = self.run_gate(api)
                self.assertEqual(result["state"], "failure")
                self.assertFalse(any(body["state"] == "success" for _, body in api.writes))
                self.assertEqual([body["state"] for _, body in api.writes[-2:]], ["failure", "failure"])

    def test_requested_or_failed_latest_run_clears_old_success_without_borrowing_jobs(self):
        for status, conclusion, expected in (("queued", None, "pending"), ("in_progress", None, "pending"), ("completed", "failure", "failure"), ("completed", "cancelled", "failure"), ("completed", "skipped", "failure")):
            with self.subTest(status=status, conclusion=conclusion):
                api = Fixture(); api.run.update(status=status, conclusion=conclusion)
                result = self.run_gate(api)
                self.assertEqual(result["state"], expected)
                self.assertFalse(any("/jobs?" in path for _, path in api.calls))
                self.assertTrue(all(body["state"] != "success" for _, body in api.writes))

    def test_failed_latest_run_revokes_existing_success_during_merge_recalculation(self):
        for kind in ("mergeable-unknown", "merge-ref-mismatch"):
            with self.subTest(kind=kind):
                api = Fixture()
                self.assertEqual(self.run_gate(api)["state"], "success")
                api.writes.clear()
                api.run["conclusion"] = "failure"
                if kind == "mergeable-unknown": api.pr["mergeable"] = None
                else: api.ref_merge = "e" * 40
                self.assertEqual(self.run_gate(api)["state"], "failure")
                last = {path: body["state"] for path, body in api.writes}
                self.assertEqual(last["/statuses/" + api.head], "failure")
                self.assertEqual(last["/statuses/" + api.merge], "failure")
                self.assertNotIn("/statuses/" + "e" * 40, last)

    def test_revocation_attempts_both_bound_targets_even_when_the_first_write_fails(self):
        api = Fixture()
        changed = False
        def drift(path, body):
            nonlocal changed
            if body["state"] == "success":
                changed = True
                api.pr["head"]["sha"] = "e" * 40
            elif changed and body["state"] == "pending" and path.endswith(api.head):
                raise WorkflowError("fixture revocation write unavailable")
        api.after_write = drift
        with self.assertRaises(Blocked): self.run_gate(api)
        self.assertEqual(api.writes[-1][0], "/statuses/" + api.merge)
        self.assertEqual(api.writes[-1][1]["state"], "pending")

    def test_head_base_or_attempt_drift_during_evidence_collection_never_gets_success(self):
        for kind in ("head", "base", "attempt", "new-run"):
            with self.subTest(kind=kind):
                api = Fixture()
                def drift(path):
                    if "/jobs?" not in path: return
                    api.after_read = None
                    if kind == "head": api.pr["head"]["sha"] = "e" * 40
                    elif kind == "base": api.base = "e" * 40
                    elif kind == "attempt": api.run["run_attempt"] = 2
                    else: api.runs.append({**api.run, "id": 92})
                api.after_read = drift
                with self.assertRaises(Blocked): self.run_gate(api)
                self.assertFalse(any(body["state"] == "success" for _, body in api.writes))

    def test_change_while_statuses_are_posted_revokes_partial_success(self):
        api = Fixture()
        def drift(_path, body):
            if body["state"] == "success":
                api.after_write = None
                api.pr["head"]["sha"] = "e" * 40
        api.after_write = drift
        with self.assertRaises(Blocked): self.run_gate(api)
        self.assertEqual([body["state"] for _, body in api.writes[-2:]], ["pending", "pending"])
        self.assertTrue(all(path in ("/statuses/" + api.head, "/statuses/" + api.merge) for path, _ in api.writes))

    def test_workflow_contract_requires_explicit_head_checkout_and_binding_at_every_job(self):
        attest.checkout_step(WORKFLOW)
        for value in (WORKFLOW.replace(b"github.event.pull_request.head.sha || ", b""),
                      WORKFLOW.replace(b"Bind Q-PET source", b"Unbound source", 1)):
            with self.assertRaises(Blocked): attest.checkout_step(value)

    def test_dispatch_environment_must_be_current_main_controller(self):
        environment = {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": stable.PROJECT, "GITHUB_REF": "refs/heads/main",
                       "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SHA": "a" * 40,
                       "GITHUB_WORKFLOW_REF": stable.PROJECT + "/.github/workflows/suite-attest.yml@refs/heads/main"}
        self.assertEqual(attest.controller_identity(environment), "a" * 40)
        for name, value in (("GITHUB_REF", "refs/heads/feature"), ("GITHUB_EVENT_NAME", "pull_request"),
                            ("GITHUB_REPOSITORY", "other/fork"), ("GITHUB_SHA", "main"),
                            ("GITHUB_WORKFLOW_REF", stable.PROJECT + "/.github/workflows/other.yml@refs/heads/main")):
            with self.subTest(name=name), self.assertRaises(Blocked): attest.controller_identity({**environment, name: value})

    def test_api_capability_cannot_write_content_prs_refs_or_follow_candidate_urls(self):
        api = attest.StatusAPI("fixture-status-token")
        reads, writes = [], []
        api.reader.get_json = lambda url: reads.append(url) or {}
        api.writer.request = lambda method, path, body: writes.append((method, path, body)) or {}
        for method, path, body in (("POST", "/git/commits", {}), ("PATCH", "/git/refs/heads/main", {}),
                                   ("PATCH", "/pulls/7", {}), ("POST", "/statuses/" + "a" * 40, {"context": "other"}),
                                   ("GET", "https://outside.invalid/secret", None), ("GET", "/actions/runs/91/artifacts", None),
                                   ("GET", "/actions/jobs/3/logs", None)):
            with self.subTest(method=method, path=path), self.assertRaises(Blocked): api.request(method, path, body)
        self.assertFalse(reads or writes)
        api.request("GET", "/actions/runs/91")
        api.request("POST", "/statuses/" + "a" * 40, {"context": attest.CONTEXT, "state": "pending"})
        self.assertEqual(reads, [stable.API + "repos/" + stable.PROJECT + "/actions/runs/91"])
        self.assertEqual(len(writes), 1)

    def test_workflow_git_tree_identity_and_regular_file_mode_are_required(self):
        for kind in ("tree-id", "truncated", "symlink"):
            with self.subTest(kind=kind):
                api = Fixture()
                original = api.request
                def altered(method, path, body=None):
                    value = original(method, path, body)
                    if method == "GET" and path == "/git/trees/" + "3" * 40:
                        if kind == "tree-id": value["sha"] = "0" * 40
                        elif kind == "truncated": value["truncated"] = True
                        else: value["tree"][0]["mode"] = "120000"
                    return value
                api.request = altered
                self.assertEqual(self.run_gate(api)["state"], "failure")
                self.assertFalse(any(body["state"] == "success" for _, body in api.writes))


if __name__ == "__main__": unittest.main()
