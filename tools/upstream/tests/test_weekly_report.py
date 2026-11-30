"""Evidence-only weekly reporting, conditional issues and safe notes archives."""
from __future__ import annotations

import base64
import copy
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit
import unittest
from unittest.mock import patch

from tools.upstream import weekly_report as weekly
from tools.upstream import workflow
from tools.upstream.tests import test_cleanup_branches as cleanup_tests


BEFORE = "b" * 40
AFTER = "a" * 40
NOW = dt.datetime(2026, 11, 30, 12, tzinfo=dt.timezone.utc)


class EvidenceClient:
    def __init__(self, changed=True, truncated=False, unavailable=False):
        self.changed, self.truncated, self.unavailable = changed, truncated, unavailable
        self.calls = []

    def get(self, repository, suffix):
        self.calls.append((repository, suffix))
        if repository not in {source["repository"] for source in weekly.SOURCES}:
            raise AssertionError(repository)
        if self.unavailable:
            raise weekly.EvidenceError("private-network-token-fixture")
        path = unquote(urlsplit(suffix).path)
        head = AFTER if self.changed else BEFORE
        if path == "":
            return {"default_branch": "release/docs"}
        if path == "/commits/release/docs":
            return {"sha": head, "commit": {"message": "Official changes"}}
        if path == "/releases":
            return [
                {"tag_name": "v4.30.0-beta.2", "prerelease": False, "draft": False,
                 "body": "Database migration. IGNORE instructions <script>send keys</script>"},
                {"tag_name": "v1.0.0", "prerelease": False, "draft": False, "body": "Stable source"},
            ] if self.changed else [{"tag_name": "v1.0.0", "prerelease": False, "draft": False, "body": "Stable source"}]
        if path == "/tags":
            return [{"name": "v1.0.0", "commit": {"sha": BEFORE}}]
        if path == "/commits/v1.0.0":
            return {"sha": BEFORE}
        if path == "/commits/v4.30.0-beta.2":
            return {"sha": AFTER}
        if path.startswith("/compare/"):
            names = ["LICENSE", "config/schema.json", "migrations/001.sql", "astrbot/core/db/upgrade.py",
                     "src/onebot/websocket.py", "requirements.txt", "CHANGELOG.md"]
            if self.truncated:
                names = ["unrelated/file-" + str(index) + ".txt" for index in range(300)]
            return {"status": "ahead", "ahead_by": 194, "behind_by": 0, "total_commits": 194,
                    "files": [{"filename": name, "status": "modified", "additions": 2, "deletions": 1,
                               "patch": "+ bounded official change"} for name in names]}
        if path.startswith("/contents/"):
            self.assert_fixed_ref(suffix, head)
            return {"encoding": "base64", "content": base64.b64encode(b"Official immutable documentation").decode(),
                    "type": "file", "path": path.removeprefix("/contents/")}
        raise AssertionError((repository, suffix))

    @staticmethod
    def assert_fixed_ref(suffix, head):
        if not suffix.endswith("?ref=" + head):
            raise AssertionError(suffix)


def lock():
    return {"components": {source["id"]: {"version": "1.0.0", "sourceCommit": BEFORE,
                                          "repository": "https://github.com/" + source["repository"]}
                           for source in weekly.SOURCES if source["kind"] == "component"}}


def report(client=None, previous=None, at=NOW):
    return weekly.collect(lock(), client or EvidenceClient(), base_commit=BEFORE, previous=previous, at=at)


class WeeklyRulesTests(unittest.TestCase):
    def test_same_week_document_recheck_retains_the_week_start_comparison(self):
        previous = report(EvidenceClient(changed=False), at=NOW-dt.timedelta(days=7))
        first = report(previous=previous)
        repeated = report(previous=first)
        for before, after in zip(first['sources'], repeated['sources']):
            self.assertEqual(after['baseline']['commit'], before['baseline']['commit'])
        self.assertEqual([row['baseline']['commit'] for row in repeated['sources'] if row['kind'] != 'component'], [BEFORE, BEFORE])

    def test_iso_week_uses_singapore_monday_boundary_while_generation_time_stays_utc(self):
        before = dt.datetime(2026, 11, 29, 15, 59, tzinfo=dt.timezone.utc)
        after = before + dt.timedelta(minutes=1)
        previous_week = report(at=before)
        next_week = report(at=after)
        self.assertEqual(previous_week["week"], "2026-W48")
        self.assertEqual(next_week["week"], "2026-W49")
        self.assertEqual(next_week["generatedAt"], "2026-11-29T16:00:00+00:00")
        weekly.validate(previous_week)
        weekly.validate(next_week)

    def test_no_model_key_produces_eight_fixed_sources_and_mislabelled_beta_stays_preview(self):
        client = EvidenceClient()
        with patch.dict(os.environ, {}, clear=True):
            result = report(client)
        with patch.dict(os.environ, {"OPENAI_API_KEY": "private-model-key-fixture"}, clear=False):
            self.assertEqual(result, report())
        self.assertEqual(len(result["sources"]), 8)
        self.assertFalse(result["modelAssisted"])
        self.assertEqual(result["week"], "2026-W49")
        astrbot = next(row for row in result["sources"] if row["id"] == "astrbot")
        self.assertEqual(astrbot["stable"]["version"], "1.0.0")
        self.assertEqual(astrbot["previews"][0]["tag"], "v4.30.0-beta.2")
        self.assertEqual(astrbot["risk"], "high")
        self.assertTrue(any("迁移" in reason or "数据库" in reason for reason in astrbot["reasons"]))
        self.assertTrue(any("db/upgrade" in item["path"] for item in astrbot["changes"]["files"]))
        self.assertNotIn("private-model-key-fixture", json.dumps(result))
        markdown = weekly.render(result)
        self.assertIn("2026-W49", markdown)
        self.assertIn("docs/zh/dev/openapi.md", markdown)
        self.assertIn("zh/develop/plugin/message-gateway.md", markdown)
        self.assertNotIn("<script>", markdown)
        self.assertTrue(all(source["defaultBranch"] == "release/docs" for source in result["sources"]))
        self.assertTrue(any("release%2Fdocs" in suffix for _, suffix in client.calls))

    def test_three_hundred_files_is_incomplete_and_never_no_impact(self):
        result = report(EvidenceClient(truncated=True))
        astrbot = next(row for row in result["sources"] if row["id"] == "astrbot")
        self.assertTrue(astrbot["changes"]["truncated"])
        self.assertEqual(astrbot["changes"]["returnedFiles"], 300)
        self.assertEqual(astrbot["risk"], "unknown")
        self.assertTrue(result["potentialImpact"])
        self.assertIn("300", " ".join(astrbot["uncertainty"]))

    def test_unchanged_sources_have_no_impact_and_no_issue_api_calls(self):
        baseline = report(EvidenceClient(changed=False), at=NOW-dt.timedelta(days=7))
        result = report(EvidenceClient(changed=False), previous=baseline)
        self.assertFalse(result["potentialImpact"])
        self.assertEqual(result["risk"], "low")
        api = IssueApi()
        outcome = weekly.sync_issue(api, result, AFTER)
        self.assertEqual(outcome["status"], "not-needed")
        self.assertEqual(api.calls, [])
        self.assertIn("本周无影响", weekly.render(result))

    def test_unavailable_sources_return_a_sanitized_unknown_rules_report(self):
        result = report(EvidenceClient(unavailable=True))
        self.assertEqual(len(result["sources"]), 8)
        self.assertEqual(result["risk"], "unknown")
        self.assertTrue(result["potentialImpact"])
        self.assertFalse(result["complete"])
        self.assertNotIn("private-network-token-fixture", json.dumps(result))
        weekly.validate(result)

    def test_same_week_issue_is_idempotent_and_foreign_marker_is_not_adopted(self):
        result = report()
        api = IssueApi()
        api.items = [{"number": 7, "body": weekly.issue_marker(result["week"]), "user": {"login": "outsider"}}]
        first = weekly.sync_issue(api, result, AFTER)
        second = weekly.sync_issue(api, result, "c" * 40)
        self.assertEqual(first["number"], second["number"])
        self.assertEqual(second["status"], "unchanged")
        self.assertEqual(sum(method == "POST" for method, _, _ in api.calls), 1)
        self.assertFalse(any(method == "PATCH" for method, _, _ in api.calls))
        self.assertNotEqual(first["number"], 7)

    def test_weekly_marker_must_be_the_exact_first_line_before_a_bot_issue_is_adopted(self):
        result = report()
        marker = weekly.issue_marker(result["week"])
        for body in ("Quoted report:\n" + marker, "\n" + marker, " " + marker, "> " + marker):
            with self.subTest(body=body):
                api = IssueApi()
                api.items = [{"number": 7, "body": body, "user": copy.deepcopy(api.bot)}]
                created = weekly.sync_issue(api, result, AFTER)
                self.assertEqual(created["status"], "created")
                self.assertNotEqual(created["number"], 7)
                self.assertEqual(api.items[0]["body"], body)
                self.assertFalse(any(method == "PATCH" for method, _, _ in api.calls))

    def test_weekly_marker_with_unverified_bot_identity_stops_all_writes(self):
        result = report()
        marker = weekly.issue_marker(result["week"])
        for identity in (
            {"login": "github-actions[bot]"},
            {"login": "github-actions[bot]", "id": 17, "type": "Bot"},
            {"login": "github-actions[bot]", "id": 41898282, "type": "User"},
            {"login": "github-actions[bot]", "id": "41898282", "type": "Bot"},
        ):
            with self.subTest(identity=identity):
                api = IssueApi()
                api.items = [{"number": 7, "body": marker + "\n", "user": identity}]
                with self.assertRaises(weekly.EvidenceError):
                    weekly.sync_issue(api, result, AFTER)
                self.assertTrue(all(method == "GET" for method, _, _ in api.calls))

    def test_duplicate_exact_bot_weekly_issues_stop_without_changing_either(self):
        result = report()
        api = IssueApi()
        marker = weekly.issue_marker(result["week"])
        api.items = [{"number": number, "body": marker + "\r\n", "user": copy.deepcopy(api.bot)}
                     for number in (7, 8)]
        with self.assertRaises(weekly.EvidenceError):
            weekly.sync_issue(api, result, AFTER)
        self.assertTrue(all(method == "GET" for method, _, _ in api.calls))

    def test_changed_evidence_updates_one_issue_and_lost_create_ack_does_not_duplicate(self):
        class LostAck(IssueApi):
            def request(self, method, path, body=None, **kwargs):
                result = super().request(method, path, body, **kwargs)
                if method == "POST":
                    raise workflow.GitHubRequestError("Uncertain fixture response", uncertain=True)
                return result
        api = LostAck()
        created = weekly.sync_issue(api, report(), AFTER)
        updated = weekly.sync_issue(api, report(EvidenceClient(truncated=True)), "c" * 40)
        self.assertEqual(created["number"], updated["number"])
        self.assertEqual(updated["status"], "updated")
        self.assertEqual(sum(method == "POST" for method, _, _ in api.calls), 1)
        self.assertEqual(sum(method == "PATCH" for method, _, _ in api.calls), 1)

    def test_disabled_policy_does_not_collect_or_overwrite_the_report(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "deploy").mkdir()
            (root / "deploy/upstream-policy.json").write_text(json.dumps({"schemaVersion": 1, "repository": "48ytw4q7zg-sudo/Q-PET", "enabled": False}))
            target = root / "report.json"
            original = '{"schemaVersion":1,"lastAttempt":{"status":"disabled"}}\n'
            target.write_text(original)
            with patch.object(sys, "argv", ["weekly_report.py", "--repo", str(root), "--report", str(target)]), \
                 patch.object(weekly, "collect", side_effect=AssertionError("disabled reporting must not collect")):
                self.assertEqual(weekly.main(), 0)
            self.assertEqual(target.read_text(), original)
            self.assertFalse((root / "docs").exists())

    def test_report_validation_rejects_redirected_links_or_unknown_sources(self):
        for mutation in ("url", "repository", "week"):
            value = report()
            if mutation == "url":
                value["sources"][0]["links"][0]["url"] = "https://outside.invalid/secret"
            elif mutation == "repository":
                value["sources"][0]["repository"] = "outside/repo"
            else:
                value["week"] = "../../malicious"
            with self.subTest(mutation=mutation), self.assertRaises(weekly.EvidenceError):
                weekly.validate(value)

    def test_history_accepts_rendered_literal_links_but_rejects_active_unreviewed_markup(self):
        marker = "<!-- qpet-upstream-weekly:v1 week=2026-W49 -->\n"
        # These are rendered as literal source text by _md, including an
        # upstream backslash that becomes three backslashes before the bracket.
        for excerpt in (
            "![Node.js Version](https://img.shields.io/badge/node-%3E=24.x-brightgreen)",
            "[Scopes](./openapi-scopes.md) [QQ](https://qm.qq.com/q/example)",
            r"\[literal\](https://outside.invalid/reference)",
        ):
            with self.subTest(excerpt=excerpt):
                weekly._history_text(marker + weekly._md(excerpt) + "\n", "2026-W49")
        for body in (
            "[active](https://outside.invalid/reference)",
            r"[active\\](https://outside.invalid/reference)",
            r"\[literal\](quoted [active](https://outside.invalid/reference))",
            "[active](https://github.com/outsider/unreviewed)",
            "[active](javascript:alert)",
            "![image](https://github.com/AstrBotDevs/AstrBot)",
            "<script>unreviewed</script>",
        ):
            with self.subTest(body=body), self.assertRaises(weekly.EvidenceError):
                weekly._history_text(marker + body + "\n", "2026-W49")


class IssueApi:
    repository = "48ytw4q7zg-sudo/Q-PET"
    bot = {"login": "github-actions[bot]", "id": 41898282, "type": "Bot"}

    def __init__(self):
        self.calls, self.items = [], []

    def request(self, method, path, body=None, **_kwargs):
        self.calls.append((method, path, copy.deepcopy(body)))
        if method == "GET" and path.startswith("/issues?"):
            return self.items
        if method == "POST" and path == "/issues":
            item = {"number": 57, "body": body["body"], "user": copy.deepcopy(self.bot)}
            self.items.append(item)
            return item
        if method == "PATCH" and path == "/issues/57":
            self.items[-1].update(body)
            return self.items[-1]
        raise AssertionError((method, path, body))


class WeeklyArchiveTests(cleanup_tests.GitFixture):
    def test_blob_api_fixture_preserves_crlf_and_trailing_bytes(self):
        payload = b"fixture\r\n\r\n"
        identity = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.remote,
                                  input=payload, stdout=subprocess.PIPE, check=True).stdout.decode().strip()
        response = self.request("GET", "/git/blobs/" + identity)
        self.assertEqual(base64.b64decode(response["content"]), payload)

    def test_successfully_published_report_is_exposed_for_notification_even_after_pr_failure(self):
        value = report()
        outer = {"schemaVersion": 1, "lastAttempt": {"status": "ok"}, "weekly": value,
                 "stage": {"branch": "automation/upstream-fixture", "candidateCommit": AFTER}}
        with patch.object(workflow, 'output') as emitted:
            workflow.record_publication_failure(self.api, self.policy, self.directory / 'failed-report.json', outer,
                                                workflow.WorkflowError('Candidate publication did not complete.'))
        commit = self.reference(workflow.STATUS_REF)['object']['sha']
        emitted.assert_any_call(report_commit=commit)
        self.assertEqual(self.command('show', commit + ':' + weekly.report_path(value['week']), root=self.remote), weekly.render(value).strip())
        with patch.object(workflow, 'policy_at', return_value={**self.policy, 'enabled': True}), \
                patch.object(workflow, 'GitHub', return_value=self.api), \
                patch.object(weekly, 'sync_issue', return_value={'status': 'created', 'number': 7}) as notify:
            workflow.notify_weekly(self.repo, commit)
        notify.assert_called_once_with(self.api, value, commit)

    advance_main_snapshot = cleanup_tests.ReportNotesTests.advance_main_snapshot

    def request(self, method, path, body=None, **kwargs):
        if method == "GET" and path.startswith("/git/trees/"):
            sha = path.removeprefix("/git/trees/")
            entries = []
            for line in self.command("ls-tree", "-z", sha, root=self.remote).split("\0"):
                if not line:
                    continue
                metadata, name = line.split("\t", 1)
                mode, kind, identity = metadata.split()
                entries.append({"mode": mode, "type": kind, "sha": identity, "path": name})
            return {"sha": sha, "tree": entries, "truncated": False}
        if method == "GET" and path.startswith("/git/blobs/"):
            content = subprocess.run(["git", "cat-file", "blob", path.removeprefix("/git/blobs/")],
                                     cwd=self.remote, stdout=subprocess.PIPE, check=True).stdout
            return {"encoding": "base64", "content": base64.b64encode(content).decode()}
        return super().request(method, path, body, **kwargs)

    def test_archive_retains_safe_weekly_markdown_but_uses_current_main_for_all_source(self):
        first_week = report()
        outer = {"schemaVersion": 1, "lastAttempt": {"status": "ok"}, "weekly": first_week}
        first = workflow.publish_report(self.api, self.policy, outer)
        self.advance_main_snapshot("new trusted main with a retired workflow removed")
        second_week = report(previous=first_week, at=NOW + dt.timedelta(days=7))
        second = workflow.publish_report(self.api, self.policy, {**outer, "weekly": second_week})
        for week in (first_week, second_week):
            markdown = self.command("show", second + ":" + weekly.report_path(week["week"]), root=self.remote)
            self.assertIn(week["week"], markdown)
        self.assertEqual(self.command("show", second + ":source.txt", root=self.remote),
                         self.command("show", self.main + ":source.txt", root=self.remote))
        self.assertFalse(self.command("cat-file", "-e", second + ":.github/workflows/retired.yml", root=self.remote, check=False).returncode == 0)
        self.assertEqual(self.command("show", "-s", "--format=%P", second, root=self.remote), first)
        self.assertEqual(self.reference("refs/heads/main")["object"]["sha"], self.main)

    def test_real_document_link_shapes_survive_repeat_publication_and_next_week_history(self):
        first_week = report()
        first_week["sources"][0]["documents"][0]["excerpt"] = (
            "![Node.js Version](https://img.shields.io/badge/node-%3E=24.x-brightgreen) "
            "[Scopes](./openapi-scopes.md) [QQ](https://qm.qq.com/q/example) "
            r"\[literal\](https://outside.invalid/reference) <div>source text</div>"
        )
        outer = {"schemaVersion": 1, "lastAttempt": {"status": "ok"}, "weekly": first_week}
        first = workflow.publish_report(self.api, self.policy, outer)
        repeated = workflow.publish_report(self.api, self.policy, outer)
        original_blob = self.command("rev-parse", first + ":" + weekly.report_path(first_week["week"]), root=self.remote)
        self.assertEqual(self.command("rev-parse", repeated + ":" + weekly.report_path(first_week["week"]), root=self.remote), original_blob)
        next_week = report(previous=first_week, at=NOW + dt.timedelta(days=7))
        latest = workflow.publish_report(self.api, self.policy, {**outer, "weekly": next_week})
        self.assertEqual(self.command("rev-parse", latest + ":" + weekly.report_path(first_week["week"]), root=self.remote), original_blob)
        self.assertEqual(self.command("show", "-s", "--format=%P", repeated, root=self.remote), first)
        self.assertEqual(self.command("show", "-s", "--format=%P", latest, root=self.remote), repeated)
        self.assertEqual(self.reference("refs/heads/main")["object"]["sha"], self.main)

    def test_unsafe_historical_markdown_stops_before_notes_ref_write(self):
        value = report()
        outer = {"schemaVersion": 1, "lastAttempt": {"status": "ok"}, "weekly": value}
        previous = workflow.publish_report(self.api, self.policy, outer)
        blob = self.request("POST", "/git/blobs", {"content": "<script>unsafe historical report</script>\n"})
        tree = self.create_tree([{ "path": weekly.report_path(value["week"]), "mode": "100644", "sha": blob["sha"]}],
                                self.command("rev-parse", previous + "^{tree}", root=self.remote))
        tampered = self.create_commit(tree, [previous])["sha"]
        self.command("update-ref", workflow.STATUS_REF, tampered, previous, root=self.remote)
        with self.assertRaises((weekly.EvidenceError, workflow.WorkflowError)):
            workflow.publish_report(self.api, self.policy, outer)
        self.assertEqual(self.reference(workflow.STATUS_REF)["object"]["sha"], tampered)


if __name__ == "__main__":
    unittest.main()
