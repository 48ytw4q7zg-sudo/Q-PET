"""Publication gates use actual Git, while GitHub writes remain isolated fixtures."""
from __future__ import annotations

import base64
import copy
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import traceback
from types import SimpleNamespace
import unittest
from http.client import IncompleteRead
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("qpet_upstream_workflow", ROOT / "tools/upstream/workflow.py")
workflow = importlib.util.module_from_spec(spec)
spec.loader.exec_module(workflow)


class MergeGateTests(unittest.TestCase):
    def setUp(self):
        self.base, self.head, self.tree = "a" * 40, "b" * 40, "c" * 40
        self.pr = {"state": "open", "draft": False, "body": workflow.MARKER,
                   "base": {"sha": self.base, "ref": "main", "repo": {"full_name": "48ytw4q7zg-sudo/Q-PET"}},
                   "head": {"sha": self.head, "ref": "automation/upstream-fixture", "repo": {"full_name": "48ytw4q7zg-sudo/Q-PET"}}}

    def gate(self, pr=None, **changes):
        values = dict(base=self.base, head=self.head, tree=self.tree,
                      actual_tree=self.tree, validation="success")
        values.update(changes)
        workflow.eligible_for_merge(pr or self.pr, self.base, **values)

    def test_requires_the_exact_successful_candidate_and_base(self):
        self.gate()
        for changes in ({"validation": "failure"}, {"validation": "skipped"},
                        {"head": "d" * 40}, {"base": "e" * 40}, {"actual_tree": "f" * 40}):
            with self.subTest(changes=changes), self.assertRaises(workflow.WorkflowError):
                self.gate(**changes)
        for field, value in (("draft", True), ("state", "closed"), ("body", "User PR")):
            pr = copy.deepcopy(self.pr)
            pr[field] = value
            with self.subTest(field=field), self.assertRaises(workflow.WorkflowError):
                self.gate(pr)
        for branch, field, value in (("base", "ref", "other-branch"), ("head", "ref", "feature/unrelated"),
                                     ("head", "repo", {"full_name": "untrusted/fork"}),
                                     ("base", "repo", {"full_name": "untrusted/fork"})):
            pr = copy.deepcopy(self.pr)
            pr[branch][field] = value
            with self.subTest(branch=branch, field=field), self.assertRaises(workflow.WorkflowError):
                self.gate(pr)

    def test_api_write_credentials_never_follow_redirects(self):
        api = workflow.GitHub("48ytw4q7zg-sudo/Q-PET", "fixture-write-token")
        requests = []
        class RedirectFixture(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass
            def do_GET(self):
                requests.append((self.path, self.headers.get("Authorization")))
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/must-not-receive-token")
                self.end_headers()
        server = ThreadingHTTPServer(("127.0.0.1", 0), RedirectFixture)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            request = workflow.Request(f"http://127.0.0.1:{server.server_port}/first", headers={"Authorization": "Bearer fixture-write-token"})
            with self.assertRaises(HTTPError) as caught:
                api.opener.open(request, timeout=5)
            self.assertEqual(caught.exception.code, 302)
            self.assertEqual(requests, [("/first", "Bearer fixture-write-token")])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_review_only_finalization_checks_identity_before_attesting_success(self):
        owner = self
        class FinalizeFixture:
            repository = "48ytw4q7zg-sudo/Q-PET"
            def __init__(self):
                self.calls = []
                self.pr = copy.deepcopy(owner.pr)
            def request(self, method, path, body=None, **_kwargs):
                self.calls.append((method, path, body))
                if path == "/pulls/123":
                    return self.pr
                if path == "/git/ref/heads/main":
                    return {"object": {"sha": owner.base}}
                if path == "/git/commits/" + owner.head:
                    return {"tree": {"sha": owner.tree}}
                return None
        policy = {"repository": FinalizeFixture.repository, "defaultBranch": "main", "autoMerge": True,
                  "reportPath": "third_party/upstream-status.json"}
        for valid in (False, True):
            api = FinalizeFixture()
            if not valid:
                api.pr["head"]["sha"] = "f" * 40
            with patch.object(workflow, "policy_at", return_value=policy), patch.object(workflow, "GitHub", return_value=api), \
                 patch.dict(os.environ, {"GITHUB_RUN_ID": "456", "GH_TOKEN": "fixture"}):
                if valid:
                    workflow.finalize(ROOT, 123, self.head, self.base, self.tree, "success", False)
                else:
                    with self.assertRaises(workflow.WorkflowError):
                        workflow.finalize(ROOT, 123, self.head, self.base, self.tree, "success", False)
            statuses = [call for call in api.calls if call[0] == "POST" and call[1].startswith("/statuses/")]
            self.assertEqual(len(statuses), 1 if valid else 0)
            self.assertFalse(any(call[0] == "PUT" and call[1].endswith("/merge") for call in api.calls))

    def test_source_updates_cannot_publish_workflows_credentials_or_escape_paths(self):
        self.assertTrue(workflow.allowed_source_change("vendor/maibot/src/example.py"))
        self.assertTrue(workflow.allowed_source_change("third_party/upstream-snapshots.json"))
        for name in (".runtime/suite/config/suite.json", "deploy/suite.json", ".github/workflows/suite.yml",
                     "vendor/maibot/.git/config", "vendor/astrbot/.venv/key", "vendor/../panel/Program.cs",
                     "vendor/maibot\\..\\.env", "tools/upstream/workflow.py"):
            with self.subTest(name=name):
                self.assertFalse(workflow.allowed_source_change(name))

    def test_weekly_policy_matches_the_actual_workflow_cron(self):
        policy = json.loads((ROOT / "deploy/upstream-policy.json").read_text())
        text = (ROOT / ".github/workflows/upstream.yml").read_text()
        self.assertIn("- cron: '" + policy["schedule"]["cron"] + "'", text)
        self.assertEqual(policy["schedule"]["timezone"], "UTC")
        self.assertIn("uses: ./.github/workflows/suite.yml", text)
        self.assertNotIn("secrets: inherit", text)


class ApiErrorDiagnosticsTests(unittest.TestCase):
    token = "github_pat_FAKE_PRIVATE_FIXTURE_DO_NOT_PRINT"

    def failed_request(self, body, headers=None, *, code=403, missing=False):
        stream = io.BytesIO(body)
        error = HTTPError("https://api.github.com/private?token=" + self.token,
                          code, "untrusted error text " + self.token, headers or {}, stream)
        api = workflow.GitHub("48ytw4q7zg-sudo/Q-PET", self.token)
        with patch.object(api.opener, "open", side_effect=error) as opened:
            if missing:
                result = api.request("GET", "/git/ref/notes/qpet-upstream-status", missing=True)
            else:
                with self.assertRaises(workflow.WorkflowError) as caught:
                    api.request("PATCH", "/git/refs/notes/qpet-upstream-status?secret=" + self.token)
                result = str(caught.exception)
            opened.assert_called_once()
        return result, stream.tell()

    def test_actions_pr_restriction_is_explicit_without_reflecting_response(self):
        for code in (403, 422):
            result, _ = self.failed_request(json.dumps({
                "message": "GitHub Actions is not permitted to create or approve pull requests. " + self.token
            }).encode(), code=code)
            self.assertIn("actions-pr-creation-disabled", result)
            self.assertNotIn(self.token, result)

    def test_workflow_permission_denial_has_only_fixed_reason_and_validated_headers(self):
        headers = {"X-Accepted-GitHub-Permissions": "contents=write; workflows=write",
                   "X-GitHub-Request-Id": "ABCD:123:456:789:ABCDEF12",
                   "Retry-After": "60", "X-RateLimit-Remaining": "4999", "X-RateLimit-Reset": "1796040000"}
        for scope in ("`workflows` permission", "`workflow` scope"):
            with self.subTest(scope=scope):
                body = json.dumps({"message": "Refusing to allow a GitHub App to create or update workflow "
                    "`.github/workflows/private.yml` without " + scope,
                    "documentation_url": "https://untrusted.invalid/" + self.token}).encode()
                message, _ = self.failed_request(body, headers)
                details = json.loads(message.split(" Diagnostics: ", 1)[1])
                self.assertEqual(details, {"reason": "workflow-write-restricted", **headers})
                self.assertNotIn(self.token, message)
                self.assertNotIn("private.yml", message)
                self.assertNotIn("untrusted.invalid", message)

    def test_malicious_response_text_and_headers_cannot_disclose_tokens(self):
        headers = {"X-Accepted-GitHub-Permissions": "contents=write; " + self.token + "=write",
                   "X-GitHub-Request-Id": self.token, "Retry-After": "1\n" + self.token,
                   "X-RateLimit-Remaining": "0" + self.token, "X-RateLimit-Reset": self.token,
                   "Authorization": "Bearer " + self.token, "Location": "https://untrusted.invalid/" + self.token}
        body = json.dumps({"message": "Forbidden: " + self.token,
                           "errors": [{"message": self.token}], "documentation_url": self.token}).encode()
        for permission in (headers["X-Accepted-GitHub-Permissions"], "contents=write\r\n" + self.token,
                           "contents=write;" * 30):
            with self.subTest(permission=permission):
                selected = {**headers, "X-Accepted-GitHub-Permissions": permission}
                message, _ = self.failed_request(body, selected)
                self.assertEqual(json.loads(message.split(" Diagnostics: ", 1)[1]), {"reason": "unknown"})
                self.assertNotIn(self.token, message)
                self.assertNotIn("untrusted.invalid", message)
                self.assertNotIn("Authorization", message)
                self.assertNotIn("\n", message)

    def test_oversized_and_non_json_error_bodies_remain_unknown_and_bounded(self):
        prefix = json.dumps({"message": "Refusing to allow an app to create workflow without workflows permission"}).encode()
        for body in (prefix + b" " * (16 * 1024), b"not JSON " + self.token.encode(), b"\xff\xfe"):
            with self.subTest(size=len(body)):
                message, consumed = self.failed_request(body)
                self.assertEqual(json.loads(message.split(" Diagnostics: ", 1)[1]), {"reason": "unknown"})
                self.assertLessEqual(consumed, 16 * 1024)
                self.assertNotIn(self.token, message)

    def test_missing_404_still_returns_none_without_reading_the_error_body(self):
        value, consumed = self.failed_request(self.token.encode(), code=404, missing=True)
        self.assertIsNone(value)
        self.assertEqual(consumed, 0)


    def test_interrupted_error_body_cannot_expose_the_original_http_error(self):
        secret = self.token
        class InterruptedBody(io.BytesIO):
            def read(self, *_args):
                raise IncompleteRead(secret.encode(), 100)
        error = HTTPError("https://untrusted.invalid/" + secret, 403,
                          "untrusted original reason " + secret, {}, InterruptedBody())
        api = workflow.GitHub("48ytw4q7zg-sudo/Q-PET", secret)
        with patch.object(api.opener, "open", side_effect=error) as opened, \
                self.assertRaises(workflow.WorkflowError) as caught:
            api.request("PATCH", "/git/refs/notes/qpet-upstream-status")
        opened.assert_called_once()
        self.assertEqual(json.loads(str(caught.exception).split(" Diagnostics: ", 1)[1]), {"reason": "unknown"})
        rendered = "".join(traceback.format_exception(caught.exception))
        self.assertNotIn(secret, rendered)
        self.assertNotIn("untrusted original reason", rendered)
        self.assertNotIn("IncompleteRead", rendered)


class FakeGitHub:
    @staticmethod
    def blob_sha(content):
        payload = content.encode("utf-8")
        return hashlib.sha1(b"blob " + str(len(payload)).encode("ascii") + b"\0" + payload).hexdigest()

    def __init__(self, base):
        self.repository = "48ytw4q7zg-sudo/Q-PET"
        self.token = "isolated-fixture-token"
        self.base = base
        self.calls = []
        self.report = None
        self.ref = None
        main_blob = self.blob_sha("trusted main contents\n")
        self.blobs = {main_blob: "trusted main contents\n"}
        main_entries = [{"path": "source.txt", "mode": "100644", "type": "blob", "sha": main_blob},
                        {"path": ".github/workflows/suite.yml", "mode": "100644", "type": "blob", "sha": main_blob}]
        self.main_tree = hashlib.sha1(json.dumps(main_entries).encode()).hexdigest()
        self.trees = {self.main_tree: main_entries}
        self.commits = {base: {"sha": base, "tree": {"sha": self.main_tree}, "parents": []}}

    def reference(self):
        return {"ref": workflow.STATUS_REF, "object": {"type": "commit", "sha": self.ref}} if self.ref else None

    def request(self, method, path, body=None, **_kwargs):
        self.calls.append((method, path, body))
        if method == "GET" and path == "/git/ref/heads/main":
            return {"ref": "refs/heads/main", "object": {"type": "commit", "sha": self.base}}
        if path == "/git/ref/heads/automation/upstream-status":
            return None
        if path == "/git/ref/notes/qpet-upstream-status":
            return self.reference()
        if method == "GET" and path.startswith("/git/commits/"):
            return self.commits[path.removeprefix("/git/commits/")]
        if method == "GET" and path.startswith("/git/trees/"):
            tree = path.removeprefix("/git/trees/").split("?", 1)[0]
            if "?recursive=1" in path:
                return {"sha": tree, "truncated": False, "tree": self.trees[tree]}
            entries, directories = [], {}
            for item in self.trees[tree]:
                name, separator, rest = item["path"].partition("/")
                if separator:
                    directories.setdefault(name, []).append({**item, "path": rest})
                else:
                    entries.append(item)
            for name, items in directories.items():
                identity = hashlib.sha1(json.dumps(items, sort_keys=True).encode()).hexdigest()
                self.trees[identity] = items
                entries.append({"path": name, "mode": "040000", "type": "tree", "sha": identity})
            return {"sha": tree, "truncated": False, "tree": entries}
        if method == "GET" and path.startswith("/git/blobs/"):
            content = self.blobs[path.removeprefix("/git/blobs/")].encode("utf-8")
            return {"encoding": "base64", "content": base64.b64encode(content).decode()}
        if method == "POST" and path == "/git/blobs":
            sha = self.blob_sha(body["content"])
            self.blobs[sha] = body["content"]
            return {"sha": sha}
        if method == "POST" and path == "/git/trees":
            sha = hashlib.sha1(json.dumps(body).encode()).hexdigest()
            entries = {entry["path"]: entry for entry in self.trees[body["base_tree"]]} if "base_tree" in body else {}
            entries.update({entry["path"]: entry for entry in body["tree"]})
            self.trees[sha] = list(entries.values())
            return {"sha": sha}
        if method == "POST" and path == "/git/commits":
            sha = hashlib.sha1(json.dumps(body).encode()).hexdigest()
            value = {"sha": sha, "tree": {"sha": body["tree"]}, "parents": [{"sha": item} for item in body["parents"]]}
            self.commits[sha] = value
            return value
        if method == "POST" and path == "/git/refs":
            if body["ref"] != workflow.STATUS_REF or self.ref:
                raise AssertionError((method, path, body))
            self.ref = body["sha"]
            tree = self.trees[self.commits[self.ref]["tree"]["sha"]]
            entry = next(item for item in tree if item["path"] == workflow.STATUS_PATH)
            self.report = json.loads(self.blobs[entry["sha"]])
            return self.reference()
        if method == "PATCH" and path == "/git/refs/notes/qpet-upstream-status":
            if body.get("force") is not False or self.commits[body["sha"]]["parents"] != [{"sha": self.ref}]:
                raise workflow.WorkflowError("Report reference refused a non-fast-forward update.")
            self.ref = body["sha"]
            tree = self.trees[self.commits[self.ref]["tree"]["sha"]]
            entry = next(item for item in tree if item["path"] == workflow.STATUS_PATH)
            self.report = json.loads(self.blobs[entry["sha"]])
            return self.reference()
        if path.startswith("/contents/third_party/upstream-status.json"):
            if method == "GET":
                return ({"encoding": "base64", "content": base64.b64encode(json.dumps(self.report).encode()).decode(), "sha": "1" * 40}
                        if self.report else None)
            raise AssertionError("Report writes must never recreate the old branch.")
        if method == "POST" and path == "/pulls":
            return {"number": 123, "html_url": "https://github.com/48ytw4q7zg-sudo/Q-PET/pull/123"}
        raise AssertionError((method, path))


class ReportTreeIdentityTests(unittest.TestCase):
    def test_paused_direct_notifier_never_constructs_a_client_or_reads_a_report(self):
        with patch.object(workflow, "policy_at", return_value={"enabled": False, "repository": "48ytw4q7zg-sudo/Q-PET"}), \
             patch.object(workflow, "GitHub", side_effect=AssertionError("Paused notifications must not use GitHub")) as client:
            workflow.notify_weekly(ROOT, "a" * 40)
        client.assert_not_called()

    def test_weekly_markdown_survives_later_notes_without_republishing_old_source(self):
        import sys
        sys.path.insert(0, str(ROOT / "tools/upstream"))
        import weekly_report
        from test_weekly_report import FocusedClient, report as evidence_report, NOW
        api = FakeGitHub("b" * 40)
        report = {"schemaVersion": 1, "lastAttempt": {"status": "ok"},
                  "weekly": evidence_report(FocusedClient(changed=False))}
        first = workflow.publish_report(api, {}, report)
        first_entries = {entry["path"]: entry for entry in api.trees[api.commits[first]["tree"]["sha"]]}
        self.assertIn("docs/upstream-reports/2026-W49.md", first_entries)
        # Only explicit report archives may carry from previous notes. Source
        # files and workflows must continue to come from current verified main.
        api.base = "e" * 40
        api.commits[api.base] = {"sha": api.base, "tree": {"sha": api.main_tree}, "parents": []}
        report["weekly"] = evidence_report(FocusedClient(changed=False), previous=report["weekly"], at=NOW + workflow.dt.timedelta(days=7))
        second = workflow.publish_report(api, {}, report)
        entries = {entry["path"]: entry for entry in api.trees[api.commits[second]["tree"]["sha"]]}
        self.assertEqual(entries["docs/upstream-reports/2026-W49.md"], first_entries["docs/upstream-reports/2026-W49.md"])
        self.assertIn("docs/upstream-reports/2026-W50.md", entries)
        self.assertEqual(api.commits[second]["parents"], [{"sha": first}])
        current_main = {entry["path"]: entry for entry in api.trees[api.main_tree]}
        for path in current_main:
            self.assertEqual(entries[path], current_main[path])
        third = workflow.publish_report(api, {}, {"schemaVersion": 1, "lastAttempt": {"status": "disabled"}})
        disabled_entries = {entry["path"]: entry for entry in api.trees[api.commits[third]["tree"]["sha"]]}
        self.assertEqual(disabled_entries["docs/upstream-reports/2026-W49.md"], entries["docs/upstream-reports/2026-W49.md"])
        self.assertEqual(disabled_entries["docs/upstream-reports/2026-W50.md"], entries["docs/upstream-reports/2026-W50.md"])

    def test_prepare_update_retains_weekly_evidence_after_manage_rewrites_report(self):
        from test_weekly_report import lock as evidence_lock, report as evidence_report
        lock = evidence_lock()
        evidence = evidence_report()
        for failure in (False, True):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / "deploy").mkdir()
                (root / "deploy/components.lock.json").write_text(json.dumps(lock))
                path = root / "report.json"
                def manage_run(command, **kwargs):
                    report = {"schemaVersion": 1, "lastAttempt": {"status": "ok"},
                              "lastSuccess": {"components": [{"status": "available"}]}}
                    code = 0
                    if "apply" in command:
                        report["stage"] = {"status": "blocked" if failure else "ready"}
                        code = 2 if failure else 0
                    path.write_text(json.dumps(report))
                    return SimpleNamespace(returncode=code)
                with patch.object(workflow, "policy_at", return_value={"enabled": True}), \
                     patch.object(workflow, "git", return_value="a" * 40), \
                     patch.object(workflow.subprocess, "run", side_effect=manage_run), \
                     patch.object(workflow.weekly_report, "collect", return_value=evidence), \
                     patch.dict(os.environ, {"GH_TOKEN": "", "GITHUB_OUTPUT": "", "GITHUB_STEP_SUMMARY": ""}):
                    code = workflow.prepare(root, path, root / "worktree", "update")
                self.assertEqual(code, 2 if failure else 0)
                self.assertEqual(json.loads(path.read_text())["weekly"], evidence)

    def test_followup_retains_legacy_weekly_data_and_existing_archive(self):
        from test_weekly_report import FocusedClient, report as evidence_report, NOW, BEFORE, AFTER
        evidence = evidence_report(FocusedClient())
        api = FakeGitHub(BEFORE)
        first = workflow.publish_report(api, {}, {"schemaVersion": 1, "lastAttempt": {"status": "ok"}, "weekly": evidence})
        archive = "docs/upstream-reports/2026-W49.md"
        original = next(item for item in api.trees[api.commits[first]["tree"]["sha"]] if item["path"] == archive)
        legacy = {"schemaVersion": 1, "checkedAt": NOW.isoformat(), "modelAssisted": False,
                  "components": [{"id": source["id"], "repository": source["repository"], "baseCommit": BEFORE,
                                  "defaultCommit": AFTER, "complete": True}
                                 for source in workflow.weekly_report.SOURCES if source["kind"] == "component"]}
        second = workflow.publish_report(api, {}, {"schemaVersion": 1, "lastAttempt": {"status": "failed"}, "weekly": legacy})
        retained = next(item for item in api.trees[api.commits[second]["tree"]["sha"]] if item["path"] == archive)
        self.assertEqual(retained, original)
        self.assertEqual(api.report["weekly"], legacy)
        self.assertEqual(api.commits[second]["parents"], [{"sha": first}])

    def test_report_cannot_select_a_different_source_branch(self):
        api = FakeGitHub("b" * 40)
        with self.assertRaisesRegex(workflow.WorkflowError, "fixed main branch"):
            workflow.publish_report(api, {"defaultBranch": "untrusted"}, {"schemaVersion": 1, "lastAttempt": {"status": "ok"}})
        self.assertEqual(api.calls, [])

    def test_invalid_main_reference_or_tree_stops_before_any_report_write(self):
        report = {"schemaVersion": 1, "lastAttempt": {"status": "ok"}}
        base = "b" * 40
        cases = [("/git/ref/heads/main", value) for value in (
            None, [], {"ref": "refs/heads/main", "object": None}, {"ref": "refs/heads/main", "object": []},
            {"ref": "refs/heads/other", "object": {"type": "commit", "sha": base}},
            {"ref": "refs/heads/main", "object": {"type": "blob", "sha": base}},
            {"ref": "refs/heads/main", "object": {"type": "commit", "sha": 123}})]
        cases += [("/git/commits/" + base, value) for value in (
            None, [], {"sha": "f" * 40, "tree": {"sha": "a" * 40}}, {"sha": base, "tree": None},
            {"sha": base, "tree": {"sha": None}}, {"sha": base, "tree": {"sha": "invalid"}})]
        for endpoint, replacement in cases:
            with self.subTest(endpoint=endpoint, replacement=replacement):
                api = FakeGitHub(base)
                actual = api.request
                def broken_main(method, path, body=None, **kwargs):
                    if (method, path) == ("GET", endpoint):
                        api.calls.append((method, path, body))
                        return replacement
                    return actual(method, path, body, **kwargs)
                with patch.object(api, "request", side_effect=broken_main), \
                        self.assertRaisesRegex(workflow.WorkflowError, "invalid .* identity"):
                    workflow.publish_report(api, {}, report)
                self.assertIsNone(api.ref)
                self.assertFalse(any(method != "GET" for method, _path, _body in api.calls))

    def test_main_change_or_invalid_identity_before_ref_write_keeps_previous_notes(self):
        report = {"schemaVersion": 1, "lastAttempt": {"status": "ok"}}
        for changed in (True, False):
            with self.subTest(changed=changed):
                api = FakeGitHub("b" * 40)
                original = workflow.publish_report(api, {}, report)
                api.calls.clear()
                actual, reads = api.request, 0
                def raced_main(method, path, body=None, **kwargs):
                    nonlocal reads
                    if (method, path) == ("GET", "/git/ref/heads/main"):
                        reads += 1
                        if reads == 2:
                            if changed:
                                api.base = "e" * 40
                            else:
                                api.calls.append((method, path, body))
                                return {"ref": "refs/heads/main", "object": None}
                    return actual(method, path, body, **kwargs)
                with patch.object(api, "request", side_effect=raced_main), self.assertRaises(workflow.WorkflowError):
                    workflow.publish_report(api, {}, report)
                self.assertEqual(api.ref, original)
                self.assertEqual(reads, 2)
                self.assertFalse(any(method in {"POST", "PATCH"} and path.startswith("/git/refs")
                                     for method, path, _body in api.calls))

    def test_invalid_parent_identity_stops_before_any_report_or_reference_write(self):
        report = {"schemaVersion": 1, "lastAttempt": {"status": "ok"}}
        for replacement in (None, {"sha": "f" * 40, "tree": {"sha": "a" * 40}},
                            {"tree": None}, {"tree": {"sha": "invalid"}}, {"tree": {"sha": None}}):
            with self.subTest(replacement=replacement):
                api = FakeGitHub("b" * 40)
                original = workflow.publish_report(api, {}, report)
                parent = copy.deepcopy(replacement)
                if isinstance(parent, dict) and "sha" not in parent:
                    parent["sha"] = original
                actual = api.request
                def broken_parent(method, path, body=None, **kwargs):
                    if (method, path) == ("GET", "/git/commits/" + original):
                        api.calls.append((method, path, body))
                        return parent
                    return actual(method, path, body, **kwargs)
                api.calls.clear()
                with patch.object(api, "request", side_effect=broken_parent), \
                     self.assertRaisesRegex(workflow.WorkflowError, "invalid tree identity"):
                    workflow.publish_report(api, {}, report)
                self.assertEqual(api.ref, original)
                self.assertFalse(any(method != "GET" for method, _path, _body in api.calls))


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="qpet-upstream-publish-")
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.repo = self.directory / "repo"
        self.repo.mkdir()
        self.run_git("init", "-b", "main")
        self.run_git("config", "user.name", "Q-PET test")
        self.run_git("config", "user.email", "qpet-tests@example.invalid")
        self.run_git("config", "core.autocrlf", "false")
        for directory in ("vendor/llbot-core", "deploy", "tools", "third_party"):
            (self.repo / directory).mkdir(parents=True, exist_ok=True)
        self.policy = {"schemaVersion": 1, "enabled": True, "autoMerge": True,
                       "repository": "48ytw4q7zg-sudo/Q-PET", "defaultBranch": "main",
                       "statusRef": workflow.STATUS_REF, "reportPath": "third_party/upstream-status.json"}
        (self.repo / "deploy/upstream-policy.json").write_text(json.dumps(self.policy))
        (self.repo / "vendor/llbot-core/index.js").write_text("original\n")
        shutil.copy2(ROOT / "tools/file-checksums.py", self.repo / "tools/file-checksums.py")
        self.run_git("add", ".")
        subprocess.run([os.sys.executable, str(self.repo / "tools/file-checksums.py"), "--write"], check=True, capture_output=True)
        self.run_git("add", "SHA256SUMS.txt")
        self.run_git("commit", "-m", "fixture base")
        self.base = self.run_git("rev-parse", "HEAD")
        self.worktree = self.directory / "candidate"
        self.branch = "automation/upstream-" + self.base[:12] + "-20261130000000"
        self.run_git("worktree", "add", "-b", self.branch, str(self.worktree), self.base)
        (self.worktree / "vendor/llbot-core/index.js").write_text("updated upstream, local patch retained\n")
        self.report_path = self.directory / "report.json"
        self.report = {"schemaVersion": 1, "lastAttempt": {"at": "2026-11-30T00:00:00Z", "status": "ok"},
                       "lastSuccess": {"components": []}, "stage": {"status": "ready", "branch": self.branch,
                       "baseCommit": self.base, "worktree": str(self.worktree), "componentIds": ["llbot"]}}
        workflow.save_report(self.report_path, self.report)
        self.api = FakeGitHub(self.base)
        self.pushes = []

    def run_git(self, *arguments):
        return subprocess.check_output(["git", "-C", str(self.repo), *arguments], text=True, stderr=subprocess.DEVNULL).strip()

    def publish(self):
        real_git = workflow.git
        def isolated_git(directory, *arguments, env=None):
            if arguments[0] == "push":
                self.pushes.append((arguments, env))
                return ""
            return real_git(directory, *arguments, env=env)
        with patch.object(workflow, "GitHub", return_value=self.api), patch.object(workflow, "git", side_effect=isolated_git), \
             patch.dict(os.environ, {"GITHUB_REPOSITORY": self.policy["repository"], "GH_TOKEN": self.api.token,
                                    "GITHUB_OUTPUT": str(self.directory / "outputs"), "GITHUB_STEP_SUMMARY": str(self.directory / "summary")}):
            workflow.publish(self.repo, self.report_path, self.worktree)

    def test_actual_git_candidate_is_committed_before_one_pr_is_published(self):
        self.publish()
        self.assertEqual(len(self.pushes), 1)
        arguments, environment = self.pushes[0]
        self.assertNotIn(self.api.token, " ".join(arguments))
        self.assertEqual(environment["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(len([c for c in self.api.calls if c[:2] == ("POST", "/pulls")]), 1)
        candidate = subprocess.check_output(["git", "-C", str(self.worktree), "rev-parse", "HEAD"], text=True).strip()
        self.assertNotEqual(candidate, self.base)
        self.assertEqual(self.api.report["stage"]["candidateCommit"], candidate)
        self.assertEqual(self.api.report["stage"]["status"], "testing")
        self.assertEqual(self.run_git("rev-parse", "main"), self.base)
        subprocess.run([os.sys.executable, str(self.worktree / "tools/file-checksums.py")], capture_output=True, check=True)

    def test_lost_pr_acknowledgement_adopts_only_the_unique_exact_candidate(self):
        for mismatch in ("wrong-tree", "wrong-branch", "ambiguous", "base-moved", None):
            with self.subTest(mismatch=mismatch):
                # Rebuild the real local candidate for each scenario.
                (self.directory / "outputs").unlink(missing_ok=True)
                workflow.git(self.worktree, "reset", "--soft", self.base)
                workflow.save_report(self.report_path, copy.deepcopy(self.report))
                self.api.base = self.base
                real_request = self.api.request
                uncertain = workflow.GitHubRequestError("GitHub API did not confirm POST /pulls.", uncertain=True)
                def recover(method, path, body=None, **kwargs):
                    self.api.calls.append((method, path, body))
                    if (method, path) == ("POST", "/pulls"):
                        raise uncertain
                    saved = workflow.load_report(self.report_path)["stage"]
                    if method == "GET" and path.startswith("/pulls?"):
                        self.assertIn("state=open", path)
                        self.assertIn("head=48ytw4q7zg-sudo%3Aautomation%2F", path)
                        self.assertIn("base=main", path)
                        pr = {"number": 432, "html_url": "https://untrusted.invalid/",
                              "state": "open", "draft": False, "body": workflow.MARKER,
                              "base": {"ref": "main", "sha": self.base, "repo": {"full_name": self.api.repository}},
                              "head": {"ref": self.branch if mismatch != "wrong-branch" else "automation/upstream-other",
                                       "sha": saved["candidateCommit"], "repo": {"full_name": self.api.repository}}}
                        if mismatch == "base-moved":
                            # Advance the simulated main with a complete commit
                            # identity so the failure report can still publish
                            # from its trusted current tree after recovery stops.
                            self.api.base = "f" * 40
                            self.api.commits[self.api.base] = {"sha": self.api.base,
                                "tree": {"sha": self.api.main_tree}, "parents": [{"sha": self.base}]}
                        return [pr, pr] if mismatch == "ambiguous" else [pr]
                    if method == "GET" and path == "/git/commits/" + saved.get("candidateCommit", ""):
                        return {"tree": {"sha": ("e" * 40 if mismatch == "wrong-tree" else saved["candidateTree"])}}
                    self.api.calls.pop()
                    return real_request(method, path, body, **kwargs)
                before = len(self.api.calls)
                with patch.object(self.api, "request", side_effect=recover):
                    if mismatch:
                        with self.assertRaises(workflow.GitHubRequestError) as caught:
                            self.publish()
                        self.assertIs(caught.exception, uncertain)
                        self.assertEqual(self.api.report["stage"]["status"], "failed")
                        # A failed candidate may notify its successfully saved
                        # report, but must not output any validation/merge input.
                        self.assertEqual((self.directory / "outputs").read_text(),
                                         "report_commit=" + self.api.ref + "\n")
                    else:
                        self.publish()
                        self.assertEqual(self.api.report["stage"]["status"], "testing")
                        self.assertEqual(self.api.report["stage"]["prUrl"], "https://github.com/" + self.api.repository + "/pull/432")
                self.assertEqual(sum(call[:2] == ("POST", "/pulls") for call in self.api.calls[before:]), 1)

    def test_rejected_pr_creation_persists_the_exact_candidate_and_failure_report(self):
        denied = workflow.WorkflowError("GitHub API returned HTTP 403 for POST /pulls.")
        real_request = self.api.request
        def reject_pr(method, path, body=None, **kwargs):
            if (method, path) == ("POST", "/pulls"):
                self.api.calls.append((method, path, body))
                saved = workflow.load_report(self.report_path)
                self.assertEqual(saved["stage"]["candidateCommit"], workflow.git(self.worktree, "rev-parse", "HEAD"))
                self.assertEqual(saved["stage"]["candidateTree"], workflow.git(self.worktree, "rev-parse", "HEAD^{tree}"))
                raise denied
            return real_request(method, path, body, **kwargs)
        with patch.object(self.api, "request", side_effect=reject_pr), self.assertRaises(workflow.WorkflowError) as caught:
            self.publish()
        self.assertIs(caught.exception, denied)
        saved = workflow.load_report(self.report_path)
        self.assertEqual(saved, self.api.report)
        self.assertEqual(saved["lastAttempt"]["status"], "failed")
        self.assertEqual(saved["lastAttempt"]["error"], str(denied))
        self.assertEqual(saved["lastSuccess"], self.report["lastSuccess"])
        self.assertEqual(saved["stage"]["status"], "failed")
        self.assertEqual(saved["stage"]["baseCommit"], self.base)
        self.assertEqual(saved["stage"]["branch"], self.branch)
        self.assertNotIn("prNumber", saved["stage"])
        text = (self.directory / "summary").read_text(encoding="utf-8")
        self.assertIn("Last attempt: **failed**", text)
        self.assertIn(str(denied), text)
        self.assertIn(saved["stage"]["candidateCommit"], text)
        self.assertEqual((self.directory / "outputs").read_text(),
                         "report_commit=" + self.api.ref + "\n")
        self.assertEqual(len(self.pushes), 1)
        self.assertEqual(len([call for call in self.api.calls if call[:2] == ("POST", "/pulls")]), 1)
        self.assertEqual(self.run_git("rev-parse", "main"), self.base)

    def test_failure_report_write_error_does_not_mask_the_rejected_pr(self):
        denied = workflow.WorkflowError("GitHub API returned HTTP 403 for POST /pulls.")
        real_request = self.api.request
        def reject_writes(method, path, body=None, **kwargs):
            if (method, path) == ("POST", "/pulls"):
                self.api.calls.append((method, path, body))
                raise denied
            if method == "POST" and path == "/git/blobs":
                self.api.calls.append((method, path, body))
                raise workflow.WorkflowError("GitHub API returned HTTP 503 for POST /git/blobs.")
            return real_request(method, path, body, **kwargs)
        stderr = io.StringIO()
        with patch.object(self.api, "request", side_effect=reject_writes), patch.object(workflow.sys, "stderr", stderr), \
             self.assertRaises(workflow.WorkflowError) as caught:
            self.publish()
        self.assertIs(caught.exception, denied)
        saved = workflow.load_report(self.report_path)
        self.assertEqual(saved["lastAttempt"]["error"], str(denied))
        self.assertEqual(saved["stage"]["status"], "failed")
        self.assertIn(str(denied), (self.directory / "summary").read_text(encoding="utf-8"))
        self.assertIn("the report notes reference; the original failure is retained", stderr.getvalue())
        self.assertNotIn("503", stderr.getvalue())
        self.assertIsNone(self.api.report)
        self.assertFalse((self.directory / "outputs").exists())
        self.assertEqual(len([call for call in self.api.calls if call[:2] == ("POST", "/pulls")]), 1)
        self.assertEqual(self.run_git("rev-parse", "main"), self.base)

    def test_invalid_archive_records_failed_publication_without_masking_the_evidence_error(self):
        invalid = workflow.weekly_report.EvidenceError("private-upstream-evidence-fixture")
        stderr = io.StringIO()
        with patch.object(workflow.weekly_report, "history_entries", side_effect=invalid) as history, \
             patch.object(workflow.sys, "stderr", stderr), self.assertRaises(workflow.weekly_report.EvidenceError) as caught:
            self.publish()
        self.assertIs(caught.exception, invalid)
        saved = workflow.load_report(self.report_path)
        self.assertEqual(saved["stage"]["status"], "failed")
        self.assertEqual(saved["lastAttempt"]["status"], "failed")
        self.assertEqual(saved["stage"]["candidateCommit"], workflow.git(self.worktree, "rev-parse", "HEAD"))
        self.assertEqual(saved["stage"]["prNumber"], 123)
        self.assertNotIn(str(invalid), json.dumps(saved))
        summary = (self.directory / "summary").read_text(encoding="utf-8")
        self.assertIn("Last attempt: **failed**", summary)
        self.assertNotIn(str(invalid), summary + stderr.getvalue())
        self.assertIn("the report notes reference; the original failure is retained", stderr.getvalue())
        self.assertEqual(history.call_count, 2)
        self.assertIsNone(self.api.report)
        self.assertFalse((self.directory / "outputs").exists())
        self.assertEqual(len([call for call in self.api.calls if call[:2] == ("POST", "/pulls")]), 1)
        self.assertEqual(self.run_git("rev-parse", "main"), self.base)

    def test_changed_main_or_out_of_scope_files_never_push(self):
        self.api.base = "f" * 40
        with self.assertRaises(workflow.WorkflowError):
            self.publish()
        self.assertFalse(self.pushes)
        self.api.base = self.base
        (self.worktree / "deploy/suite.json").write_text('{"apiKey":"fixture"}')
        with self.assertRaises(workflow.WorkflowError):
            self.publish()
        self.assertFalse(self.pushes)

    def test_real_non_ascii_upstream_filenames_are_published_without_git_quoting(self):
        path = self.worktree / "vendor/llbot-core/doc/更新日志.txt"
        path.parent.mkdir()
        path.write_text("官方更新说明\n", encoding="utf-8")
        self.publish()
        self.assertEqual(len(self.pushes), 1)
        tracked = subprocess.check_output(["git", "-C", str(self.worktree), "show",
                                           "HEAD:vendor/llbot-core/doc/更新日志.txt"])
        self.assertEqual(tracked, path.read_bytes())

    def test_already_staged_upstream_deletion_is_published_without_readding_absent_path(self):
        (self.worktree / "vendor/llbot-core/index.js").unlink()
        subprocess.run(["git", "-C", str(self.worktree), "add", "--all", "--", "vendor/llbot-core/index.js"], check=True, capture_output=True)
        replacement = self.worktree / "vendor/llbot-core/replacement.js"
        replacement.write_text("new upstream entry\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.worktree), "add", "--", "vendor/llbot-core/replacement.js"], check=True)
        self.publish()
        self.assertEqual(len(self.pushes), 1)
        names = subprocess.check_output(["git", "-C", str(self.worktree), "ls-tree", "-r", "--name-only", "HEAD"], text=True)
        self.assertNotIn("vendor/llbot-core/index.js", names.splitlines())
        self.assertIn("vendor/llbot-core/replacement.js", names.splitlines())
        subprocess.run([os.sys.executable, str(self.worktree / "tools/file-checksums.py")], capture_output=True, check=True)

    def test_unstaged_upstream_deletion_and_literal_path_are_published(self):
        (self.worktree / "vendor/llbot-core/index.js").unlink()
        name = "vendor/llbot-core/[entry].js"
        (self.worktree / name).write_bytes(b"literal filename\n")
        self.publish()
        self.assertEqual(len(self.pushes), 1)
        content = subprocess.check_output(["git", "-C", str(self.worktree), "show", "HEAD:" + name])
        self.assertEqual(content, b"literal filename\n")

    def test_hidden_staged_out_of_scope_change_is_rejected(self):
        path = self.worktree / "deploy/suite.json"
        path.write_text('{"private":"fixture"}')
        subprocess.run(["git", "-C", str(self.worktree), "add", "deploy/suite.json"], check=True)
        path.unlink()  # HEAD-to-worktree diff no longer exposes the staged file.
        with self.assertRaises(workflow.WorkflowError):
            self.publish()
        self.assertFalse(self.pushes)

    def test_failed_check_keeps_previous_success_but_never_creates_a_pr(self):
        self.report["lastAttempt"]["status"] = "failed"
        self.report["lastAttempt"]["error"] = "Rate limit"
        workflow.save_report(self.report_path, self.report)
        self.publish()
        self.assertFalse(self.pushes)
        self.assertEqual(self.api.report["lastAttempt"]["status"], "failed")
        self.assertIn("lastSuccess", self.api.report)
        self.assertFalse(any(call[:2] == ("POST", "/pulls") for call in self.api.calls))


class MergedMainValidationTests(unittest.TestCase):
    def setUp(self):
        self.repository = "48ytw4q7zg-sudo/Q-PET"
        self.head, self.base = "c" * 40, "a" * 40
        self.current_main = self.head
        self.calls, self.runs = [], []
        self.lose_ack, self.move_on_dispatch, self.hide_run = False, False, False
        self.prior_dispatch = False
        self.workflow_id = 17

    def run_record(self, **changes):
        return {"id": 789, "workflow_id": self.workflow_id, "path": ".github/workflows/suite.yml",
                "head_sha": self.head, "head_branch": "main", "event": "workflow_dispatch",
                "repository": {"full_name": self.repository}, "status": "queued", "conclusion": None, **changes}

    def request(self, method, path, body=None, **_kwargs):
        self.calls.append((method, path, body))
        if method == "GET" and path == "/git/ref/heads/main":
            return {"ref": "refs/heads/main", "object": {"type": "commit", "sha": self.current_main}}
        if method == "GET" and path == "/actions/workflows/suite.yml":
            return {"id": self.workflow_id, "path": ".github/workflows/suite.yml", "state": "active"}
        if method == "GET" and path.startswith("/actions/workflows/17/runs?"):
            return {"total_count": len(self.runs), "workflow_runs": self.runs}
        if method == "GET" and path == "/actions/runs/789":
            return next(row for row in self.runs if row["id"] == 789)
        if method == "GET" and path.startswith("/actions/runs/456/attempts/"):
            jobs = ([{"name": "Run independent checks for merged main", "steps": [
                {"name": "Dispatch or locate the exact merged main suite run", "status": "completed", "conclusion": "failure"}]}]
                if self.prior_dispatch else [])
            return {"total_count": len(jobs), "jobs": jobs}
        if method == "POST" and path == "/actions/workflows/suite.yml/dispatches":
            self.assertEqual(body, {"ref": "main"})
            if self.move_on_dispatch:
                self.current_main = "f" * 40
            if not self.hide_run:
                self.runs.append(self.run_record(head_sha=self.current_main))
            if self.lose_ack:
                raise workflow.GitHubRequestError("Uncertain dispatch fixture", uncertain=True)
            return None
        raise AssertionError((method, path, body))

    def dispatch(self, attempt="1"):
        with patch.object(workflow, "policy_at", return_value={"repository": self.repository, "defaultBranch": "main"}), \
             patch.object(workflow, "GitHub", return_value=self), patch.object(workflow.time, "sleep"), \
             patch.dict(os.environ, {"GH_TOKEN": "fixture", "GITHUB_RUN_ID": "456", "GITHUB_RUN_ATTEMPT": attempt}):
            return workflow.dispatch_main_validation(ROOT, self.head)

    def test_confirmed_merge_dispatches_one_suite_and_reports_only_observed_run_state(self):
        result = self.dispatch()
        self.assertEqual(result["commit"], self.head)
        self.assertEqual(result["runStatus"], "queued")
        self.assertIsNone(result["conclusion"])
        self.assertEqual(result["runUrl"], "https://github.com/" + self.repository + "/actions/runs/789")
        self.assertEqual(sum(method == "POST" for method, _, _ in self.calls), 1)

    def test_existing_exact_main_run_is_reused_without_dispatch(self):
        self.runs = [self.run_record(event="push", status="completed", conclusion="success")]
        result = self.dispatch()
        self.assertEqual(result["dispatch"], "existing")
        self.assertEqual(result["runId"], 789)
        self.assertFalse(any(method == "POST" for method, _, _ in self.calls))

    def test_lost_dispatch_ack_is_read_back_without_repeating_post(self):
        self.lose_ack = True
        result = self.dispatch()
        self.assertEqual(result["runId"], 789)
        self.assertEqual(sum(method == "POST" for method, _, _ in self.calls), 1)

    def test_main_move_before_or_during_dispatch_never_claims_the_other_commit(self):
        self.current_main = "f" * 40
        with self.assertRaises(workflow.WorkflowError):
            self.dispatch()
        self.assertFalse(any(method == "POST" for method, _, _ in self.calls))
        self.current_main, self.move_on_dispatch = self.head, True
        with self.assertRaises(workflow.WorkflowError):
            self.dispatch()
        self.assertEqual(sum(method == "POST" for method, _, _ in self.calls), 1)

    def test_unobserved_accepted_dispatch_is_pending_and_uncertain_is_unknown(self):
        self.hide_run = True
        result = self.dispatch()
        self.assertEqual(result["dispatch"], "accepted-run-pending")
        self.assertEqual(result["runStatus"], "pending")
        self.assertEqual(result["runUrl"], "")
        self.lose_ack = True
        result = self.dispatch()
        self.assertEqual(result["dispatch"], "unconfirmed")
        self.assertEqual(result["runStatus"], "unknown")
        self.assertEqual(sum(method == "POST" for method, _, _ in self.calls), 2)

    def test_job_retry_with_prior_started_dispatch_reads_back_and_does_not_post_again(self):
        self.prior_dispatch = True
        result = self.dispatch(attempt="2")
        self.assertEqual(result["dispatch"], "unconfirmed")
        self.assertFalse(any(method == "POST" for method, _, _ in self.calls))
        self.runs = [self.run_record()]
        result = self.dispatch(attempt="2")
        self.assertEqual(result["runId"], 789)
        self.assertFalse(any(method == "POST" for method, _, _ in self.calls))

    def test_mismatched_run_identity_stops_before_a_duplicate_dispatch(self):
        for changes in ({"head_sha": "f" * 40}, {"head_branch": "feature"}, {"workflow_id": 99},
                        {"repository": {"full_name": "untrusted/fork"}}):
            self.runs = [self.run_record(**changes)]
            with self.subTest(changes=changes), self.assertRaises(workflow.WorkflowError):
                self.dispatch()
        self.assertFalse(any(method == "POST" for method, _, _ in self.calls))

    def test_followup_job_alone_has_actions_write_and_uses_the_trusted_base_controller(self):
        text = (ROOT / ".github/workflows/upstream.yml").read_text()
        self.assertEqual(text.count("actions: write"), 1)
        dispatch = text.split("  validate_main:\n", 1)[1]
        self.assertIn("needs: [prepare, finalize]", dispatch)
        self.assertIn("needs.finalize.outputs.main_commit", dispatch)
        self.assertIn("ref: ${{ needs.prepare.outputs.base_sha }}", dispatch)
        self.assertNotIn("contents: write", dispatch)
        self.assertNotIn("pull-requests: write", dispatch)


class AtomicFinalizationTests(unittest.TestCase):
    """Use an actual Git receive operation to exercise the base-advance race."""
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="qpet-upstream-finalize-")
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.repo = self.directory / "repo"
        self.repo.mkdir()
        self.run_git("init", "-b", "main")
        self.run_git("config", "user.name", "Q-PET test")
        self.run_git("config", "user.email", "qpet-tests@example.invalid")
        (self.repo / "source.txt").write_text("base\n")
        self.run_git("add", ".")
        self.run_git("commit", "-m", "base")
        self.base = self.run_git("rev-parse", "HEAD")
        self.branch = "automation/upstream-fixture"
        self.run_git("checkout", "-b", self.branch)
        (self.repo / "source.txt").write_text("verified candidate\n")
        self.run_git("commit", "-am", "candidate")
        self.head, self.tree = self.run_git("rev-parse", "HEAD"), self.run_git("rev-parse", "HEAD^{tree}")
        self.remote = self.directory / "remote.git"
        self.run_git("clone", "--bare", str(self.repo), str(self.remote))
        self.policy = {"repository": "48ytw4q7zg-sudo/Q-PET", "defaultBranch": "main", "autoMerge": True,
                       "reportPath": "third_party/upstream-status.json"}
        self.pr = {"state": "open", "draft": False, "body": workflow.MARKER,
                   "base": {"sha": self.base, "ref": "main", "repo": {"full_name": self.policy["repository"]}},
                   "head": {"sha": self.head, "ref": self.branch, "repo": {"full_name": self.policy["repository"]}}}
        self.calls, self.stages = [], []
        self.merged_sha = None
        self.advance_main = False
        self.lose_ack = False
        self.delay_pr = False
        self.concurrent = None

    def run_git(self, *arguments, directory=None):
        return subprocess.check_output(["git", "-C", str(directory or self.repo), *arguments], text=True,
                                       stderr=subprocess.DEVNULL).strip()

    def commit_tree(self, tree, parents, message):
        command = ["git", "-C", str(self.repo), "commit-tree", tree]
        for parent in parents:
            command += ["-p", parent]
        return subprocess.check_output(command, input=message, text=True).strip()

    def request(self, method, path, body=None, **_kwargs):
        self.calls.append((method, path, body))
        if path == "/pulls/123":
            pr = copy.deepcopy(self.pr)
            if self.merged_sha and not self.delay_pr and self.run_git("rev-parse", "main", directory=self.remote) == self.merged_sha:
                pr.update(merged=True, state="closed", merge_commit_sha=self.merged_sha)
            return pr
        if path == "/git/ref/heads/main":
            return {"object": {"sha": self.run_git("rev-parse", "main", directory=self.remote)}}
        if path == "/git/commits/" + self.head:
            return {"tree": {"sha": self.tree}}
        if method == "POST" and path.startswith("/statuses/"):
            return {}
        if method == "POST" and path == "/git/commits":
            self.merged_sha = self.commit_tree(body["tree"], body["parents"], body["message"])
            return {"sha": self.merged_sha, "tree": {"sha": body["tree"]},
                    "parents": [{"sha": parent} for parent in body["parents"]]}
        if method == "PATCH" and path == "/git/refs/heads/main":
            self.assertFalse(body["force"])
            if self.advance_main:
                self.concurrent = self.commit_tree(self.run_git("rev-parse", self.base + "^{tree}"),
                                                   [self.base], "unrelated concurrent user change")
                self.run_git("push", str(self.remote), self.concurrent + ":refs/heads/main")
            result = subprocess.run(["git", "-C", str(self.repo), "push", str(self.remote),
                                     body["sha"] + ":refs/heads/main"], capture_output=True, text=True)
            if result.returncode:
                raise workflow.WorkflowError("GitHub ref update rejected a non-fast-forward merge.")
            if self.lose_ack:
                raise workflow.WorkflowError("The ref update acknowledgement was lost.")
            return {"object": {"sha": body["sha"]}}
        raise AssertionError((method, path))

    def finalize(self, result="success"):
        with patch.object(workflow, "policy_at", return_value=self.policy), \
             patch.object(workflow, "GitHub", return_value=self), \
             patch.object(workflow, "update_stage_report", side_effect=lambda *_a, **kw: self.stages.append(kw)), \
             patch.object(workflow.time, "sleep"), \
             patch.dict(os.environ, {"GITHUB_RUN_ID": "456", "GH_TOKEN": "fixture"}):
            workflow.finalize(self.repo, 123, self.head, self.base, self.tree, result, True)

    def test_exact_tested_tree_is_merged_with_both_parents_and_pr_confirmed(self):
        self.finalize()
        self.assertEqual(self.run_git("rev-parse", "main", directory=self.remote), self.merged_sha)
        self.assertEqual(self.run_git("show", "-s", "--format=%T %P", self.merged_sha),
                         self.tree + " " + self.base + " " + self.head)
        self.assertEqual(self.stages[-1]["status"], "merged")
        self.assertFalse(any(method == "PUT" and path.endswith("/merge") for method, path, _ in self.calls))

    def test_concurrent_base_commit_is_atomically_preserved_without_force_or_retry(self):
        self.advance_main = True
        with self.assertRaisesRegex(workflow.WorkflowError, "non-fast-forward"):
            self.finalize()
        self.assertEqual(self.run_git("rev-parse", "main", directory=self.remote), self.concurrent)
        self.assertEqual(self.stages[-1]["status"], "merge_blocked")
        self.assertEqual(sum(path == "/git/refs/heads/main" for _, path, _ in self.calls), 1)

    def test_lost_write_ack_is_resolved_by_reading_the_ref_without_resending(self):
        self.lose_ack = True
        self.finalize()
        self.assertEqual(self.stages[-1]["status"], "merged")
        self.assertEqual(sum(path == "/git/refs/heads/main" for _, path, _ in self.calls), 1)

    def test_pr_index_delay_does_not_hide_successful_main_update(self):
        self.delay_pr = True
        with patch.object(workflow, "output") as outputs:
            self.finalize()
        outputs.assert_any_call(main_commit=self.merged_sha)
        self.assertEqual(self.stages[-1]["status"], "main_updated_pending_pr")
        self.assertEqual(self.run_git("rev-parse", "main", directory=self.remote), self.merged_sha)

    def test_failed_validation_never_creates_or_updates_a_merge_ref(self):
        with patch.object(workflow, "output") as outputs, self.assertRaises(workflow.WorkflowError):
            self.finalize("failure")
        outputs.assert_not_called()
        self.assertIsNone(self.merged_sha)
        self.assertEqual(self.run_git("rev-parse", "main", directory=self.remote), self.base)

    def test_confirmed_main_output_survives_followup_report_failure(self):
        with patch.object(workflow, "policy_at", return_value=self.policy), \
             patch.object(workflow, "GitHub", return_value=self), \
             patch.object(workflow, "update_stage_report", side_effect=workflow.WorkflowError("Report write fixture failed")), \
             patch.object(workflow, "output") as outputs, patch.object(workflow.time, "sleep"), \
             patch.dict(os.environ, {"GITHUB_RUN_ID": "456", "GH_TOKEN": "fixture"}), \
             self.assertRaisesRegex(workflow.WorkflowError, "Report write fixture failed"):
            workflow.finalize(self.repo, 123, self.head, self.base, self.tree, "success", True)
        outputs.assert_any_call(main_commit=self.merged_sha)
        self.assertEqual(self.run_git("rev-parse", "main", directory=self.remote), self.merged_sha)

    def test_confirmed_merge_retains_candidate_until_manual_archive_and_confirmation(self):
        self.policy["cleanupMergedBranches"] = True
        actual_run = subprocess.run

        def worker(command, *args, **kwargs):
            self.assertFalse(len(command) > 1 and str(command[1]).endswith("cleanup_branches.py"))
            return actual_run(command, *args, **kwargs)

        with patch.object(workflow.subprocess, "run", side_effect=worker):
            self.finalize()
        self.assertEqual(self.stages[-1]["status"], "merged")
        self.assertEqual(self.stages[-1]["branchCleanup"], {
            "status": "awaiting_manual_archive_and_confirmation",
            "name": self.branch, "sha": self.head, "mainCommit": self.merged_sha,
        })

    def test_pending_pr_confirmation_never_launches_branch_cleanup(self):
        self.policy["cleanupMergedBranches"] = True
        self.delay_pr = True
        actual_run = subprocess.run
        def worker(command, *args, **kwargs):
            self.assertFalse(len(command) > 1 and str(command[1]).endswith("cleanup_branches.py"))
            return actual_run(command, *args, **kwargs)
        with patch.object(workflow.subprocess, "run", side_effect=worker):
            self.finalize()
        self.assertEqual(self.stages[-1]["branchCleanup"]["status"], "awaiting_pr_confirmation")


if __name__ == "__main__":
    unittest.main()
