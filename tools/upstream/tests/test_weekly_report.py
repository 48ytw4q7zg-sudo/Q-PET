"""Evidence-only weekly reporting, conditional issues and safe notes archives."""
from __future__ import annotations

import base64
import copy
import datetime as dt
import hashlib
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


def next_week(value, days=7):
    later = copy.deepcopy(value)
    generated = dt.datetime.fromisoformat(value["generatedAt"]) + dt.timedelta(days=days)
    year, number, _ = generated.astimezone(weekly.REPORT_TIMEZONE).isocalendar()
    later.update(week=f"{year:04d}-W{number:02d}", generatedAt=generated.isoformat(), baseCommit="c" * 40)
    return later


class WeeklyRulesTests(unittest.TestCase):
    def test_documentation_baseline_retains_legacy_bounded_non_document_patches(self):
        class PartialSource(EvidenceClient):
            def __init__(self, patch):
                super().__init__()
                self.patch = patch

            def get(self, repository, suffix):
                value = super().get(repository, suffix)
                if repository == "Mai-with-u/docs" and suffix.startswith("/compare/"):
                    value["files"] = [{"filename": "src/gateway.ts", "status": "modified",
                                       "additions": 1, "deletions": 0, "patch": self.patch}]
                return value

        warm = report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))
        for partial_patch in ("", "+ " + "x" * 398, "+ " + "x" * 401):
            with self.subTest(length=len(partial_patch)):
                incomplete = report(PartialSource(partial_patch), previous=warm)
                row = next(row for row in incomplete["sources"] if row["id"] == "maibot-docs")
                # Older valid reports did not flag bounded non-Markdown code
                # patches as truncated. Their unseen range must still be read.
                self.assertFalse(row["uncertainty"])
                self.assertFalse(row["changes"]["truncated"])
                client = EvidenceClient()
                recovered = report(client, previous=json.loads(json.dumps(incomplete)),
                                   at=NOW + dt.timedelta(days=7))
                current = next(row for row in recovered["sources"] if row["id"] == "maibot-docs")
                self.assertEqual(current["baseline"]["commit"], BEFORE)
                self.assertIn(("Mai-with-u/docs", f"/compare/{BEFORE}...{AFTER}?per_page=10"), client.calls)
                self.assertTrue(current["potentialImpact"])
                self.assertFalse(current["uncertainty"])

    def test_documentation_recovery_rechecks_the_last_complete_baseline(self):
        class IncompleteDocumentation(EvidenceClient):
            def __init__(self, failure):
                super().__init__()
                self.failure = failure

            def get(self, repository, suffix):
                if repository == "Mai-with-u/docs":
                    if (self.failure == "compare" and suffix.startswith("/compare/") or
                            self.failure == "tip" and suffix.startswith("/commits/") or
                            self.failure == "document" and suffix.startswith("/contents/zh/develop/plugin/tools.md")):
                        raise weekly.EvidenceError("temporary evidence failure")
                    value = super().get(repository, suffix)
                    if suffix.startswith("/compare/"):
                        if self.failure in {"file-cap", "excerpt-cap"}:
                            count = 300 if self.failure == "file-cap" else 9
                            value["files"] = [{"filename": f"docs/change-{index}.md", "status": "modified",
                                               "additions": 1, "deletions": 0, "patch": "+ updated guidance"}
                                              for index in range(count)]
                        elif self.failure in {"missing-patch", "large-patch"}:
                            value["files"] = [{"filename": "docs/guide.md", "status": "modified",
                                               "additions": 1, "deletions": 0,
                                               "patch": "" if self.failure == "missing-patch" else "+ " + "x" * 401}]
                        elif self.failure in {"diverged", "unknown"}:
                            value["status"] = self.failure
                    return value
                return super().get(repository, suffix)

        warm = report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))
        for failure in ("compare", "tip", "document", "file-cap", "excerpt-cap", "missing-patch", "large-patch", "diverged", "unknown"):
            with self.subTest(failure=failure):
                incomplete = report(IncompleteDocumentation(failure), previous=warm)
                failed_row = next(row for row in incomplete["sources"] if row["id"] == "maibot-docs")
                self.assertTrue(failed_row["uncertainty"])
                self.assertFalse(incomplete["complete"])
                # A serialized report is the persisted boundary between jobs.
                client = EvidenceClient()
                recovered = report(client, previous=json.loads(json.dumps(incomplete)), at=NOW + dt.timedelta(days=7))
                row = next(row for row in recovered["sources"] if row["id"] == "maibot-docs")
                self.assertEqual(row["baseline"]["commit"], BEFORE)
                self.assertIn(("Mai-with-u/docs", f"/compare/{BEFORE}...{AFTER}?per_page=10"), client.calls)
                self.assertEqual(row["changes"]["status"], "ahead")
                self.assertTrue(row["potentialImpact"])
                self.assertFalse(row["uncertainty"])
                # Another source with complete evidence advances independently.
                other = next(row for row in recovered["sources"] if row["id"] == "llbot-docs")
                self.assertEqual(other["baseline"]["commit"], AFTER)

    def test_lossy_non_document_patch_does_not_advance_documentation_baseline(self):
        class LossyPatch(EvidenceClient):
            def __init__(self, removed):
                super().__init__()
                self.removed = removed

            def get(self, repository, suffix):
                value = super().get(repository, suffix)
                if repository == "Mai-with-u/docs" and suffix.startswith("/compare/"):
                    value["files"] = [{"filename": "src/gateway.ts", "status": "modified",
                                       "additions": 1, "deletions": 0,
                                       "patch": '+ route = "sess' + self.removed + 'ion"\n'}]
                return value

        warm = report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))
        for removed in ("\u200b", "\u2060", "\x00", "\x7f", "\u200b" * 401):
            with self.subTest(codepoint=ord(removed[0]), count=len(removed)):
                incomplete = json.loads(json.dumps(report(LossyPatch(removed), previous=warm)))
                weekly.validate(incomplete)
                client = EvidenceClient()
                recovered = report(client, previous=incomplete, at=NOW + dt.timedelta(days=7))
                row = next(row for row in recovered["sources"] if row["id"] == "maibot-docs")
                self.assertEqual(row["baseline"]["commit"], BEFORE)
                self.assertIn(("Mai-with-u/docs", f"/compare/{BEFORE}...{AFTER}?per_page=10"), client.calls)
                self.assertFalse(incomplete["complete"])
                self.assertTrue(row["potentialImpact"])
                self.assertFalse(row["uncertainty"])

    def test_legacy_lossy_document_report_keeps_its_unreviewed_baseline(self):
        class DocumentationHead(EvidenceClient):
            def __init__(self, head):
                super().__init__(changed=False)
                self.head = head

            def get(self, repository, suffix):
                delegated = suffix.replace("?ref=" + self.head, "?ref=" + BEFORE) if repository == "Mai-with-u/docs" else suffix
                value = super().get(repository, delegated)
                if repository == "Mai-with-u/docs":
                    if unquote(urlsplit(suffix).path) == "/commits/release/docs":
                        value["sha"] = self.head
                    if suffix.startswith("/compare/"):
                        value["files"] = [{"filename": "docs/onebot-guide.md", "status": "modified",
                                           "additions": 1, "deletions": 0, "patch": '+ OneBot route = "session"\n'}]
                return value

        warm = report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))
        for row in warm["sources"]:
            row.pop("patchEvidenceVersion", None)
        # The initial fixed-document observation may still seed a comparison.
        historical = report(DocumentationHead(AFTER), previous=warm)
        for row in historical["sources"]:
            row.pop("patchEvidenceVersion", None)
        # Exact canonical digest captured from the actual 5ba6951 collector
        # when its raw patch contained sess\u200bion. Do not relabel its proof.
        self.assertEqual(hashlib.sha256(json.dumps(historical, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
                         "9241a4210018bebc1908736b7d709f9d8d3140950577a0bde44abd3470b6716f")
        weekly.validate(historical)
        client = DocumentationHead("d" * 40)
        recovered = report(client, previous=historical, at=NOW + dt.timedelta(days=7))
        row = next(row for row in recovered["sources"] if row["id"] == "maibot-docs")
        self.assertEqual(row["baseline"]["commit"], BEFORE)
        self.assertIn(("Mai-with-u/docs", f"/compare/{BEFORE}...{'d' * 40}?per_page=10"), client.calls)
        self.assertEqual(row["patchEvidenceVersion"], 1)
        self.assertTrue(row["potentialImpact"])
        self.assertFalse(row["uncertainty"])

    def test_documentation_baseline_survives_repeated_failures_and_same_week_recovery(self):
        class MissingCompare(EvidenceClient):
            def get(self, repository, suffix):
                if repository == "Mai-with-u/docs" and suffix.startswith("/compare/"):
                    raise weekly.EvidenceError("temporary comparison failure")
                return super().get(repository, suffix)

        previous = report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))
        for days in (0, 1, 7, 14):
            previous = report(MissingCompare(), previous=previous, at=NOW + dt.timedelta(days=days))
            row = next(row for row in previous["sources"] if row["id"] == "maibot-docs")
            self.assertEqual(row["baseline"]["commit"], BEFORE)
            self.assertEqual(row["changes"]["status"], "unavailable")
        recovered = report(previous=previous, at=NOW + dt.timedelta(days=14, hours=1))
        repeated = report(previous=recovered, at=NOW + dt.timedelta(days=14, hours=2))
        for value in (recovered, repeated):
            row = next(row for row in value["sources"] if row["id"] == "maibot-docs")
            self.assertEqual(row["baseline"]["commit"], BEFORE)
            self.assertEqual(row["changes"]["status"], "ahead")
            self.assertFalse(row["uncertainty"])
        next_report = report(previous=repeated, at=NOW + dt.timedelta(days=21))
        row = next(row for row in next_report["sources"] if row["id"] == "maibot-docs")
        self.assertEqual(row["baseline"]["commit"], AFTER)
        self.assertEqual(row["changes"]["status"], "identical")

    def test_first_documentation_observation_seeds_only_after_all_documents_are_read(self):
        class MissingInitialDocument(EvidenceClient):
            def get(self, repository, suffix):
                if repository == "Mai-with-u/docs" and suffix.startswith("/contents/zh/develop/plugin/tools.md"):
                    raise weekly.EvidenceError("initial document unavailable")
                return super().get(repository, suffix)

        first = report(MissingInitialDocument(changed=False))
        failed = next(row for row in first["sources"] if row["id"] == "maibot-docs")
        self.assertEqual(failed["baseline"]["commit"], "")
        self.assertEqual(failed["headCommit"], BEFORE)
        recovered = report(EvidenceClient(changed=False), previous=first, at=NOW + dt.timedelta(days=7))
        row = next(row for row in recovered["sources"] if row["id"] == "maibot-docs")
        self.assertEqual(row["baseline"]["commit"], "")
        self.assertEqual(row["changes"]["status"], "unavailable")
        self.assertTrue(row["potentialImpact"])
        self.assertEqual(len(row["documents"]), 4)
        ready = report(EvidenceClient(changed=False), previous=recovered, at=NOW + dt.timedelta(days=14))
        row = next(row for row in ready["sources"] if row["id"] == "maibot-docs")
        self.assertEqual(row["baseline"]["commit"], BEFORE)
        self.assertEqual(row["changes"]["status"], "identical")
        self.assertFalse(row["uncertainty"])

    def test_first_complete_documentation_observation_can_seed_a_new_week_comparison(self):
        first = report(EvidenceClient(changed=False))
        self.assertTrue(all(row["uncertainty"] for row in first["sources"] if row["kind"] == "documentation"))
        client = EvidenceClient()
        following = report(client, previous=first, at=NOW + dt.timedelta(days=7))
        for row in following["sources"]:
            if row["kind"] == "documentation":
                self.assertEqual(row["baseline"]["commit"], BEFORE)
                self.assertEqual(row["changes"]["status"], "ahead")
                self.assertFalse(row["uncertainty"])
                self.assertIn((row["repository"], f"/compare/{BEFORE}...{AFTER}?per_page=10"), client.calls)

    def test_historical_rule_profiles_remain_readable_without_relabeling_their_evidence(self):
        # Captured from the actual synthetic collectors at b872853 (extended
        # v1), fc4af94 (extended v2), and 878cd21 (compact unversioned v1).
        fixtures = Path(__file__).parent / "fixtures/weekly"
        for name in ("rules-v1-extended.json", "rules-v1-compact.json", "rules-v2-extended.json"):
            with self.subTest(profile=name):
                historical = json.loads((fixtures / name).read_text("utf-8"))
                original = copy.deepcopy(historical)
                weekly.validate(historical)
                weekly._history_text(weekly.render(historical), historical["week"])
                current = report(EvidenceClient(changed=False), previous=historical, at=NOW + dt.timedelta(days=7))
                self.assertEqual(current.get("rulesVersion"), 2)
                self.assertEqual(historical, original)
                weekly.validate(json.loads(json.dumps(current)))
                weekly._history_text(weekly.render(current), current["week"])
                forged = copy.deepcopy(historical)
                forged["sources"][0]["reasons"] = ["A different assessment was substituted."]
                with self.assertRaises(weekly.EvidenceError):
                    weekly.validate(forged)

    def test_fresh_rules_are_explicit_and_unknown_versions_are_rejected(self):
        value = report()
        self.assertEqual(value.get("rulesVersion"), 2)
        for version in (True, False, 0, 3, 2.0, "2", None):
            with self.subTest(version=version), self.assertRaises(weekly.EvidenceError):
                weekly.validate({**value, "rulesVersion": version})

    def test_fresh_collection_identifies_loss_aware_patch_evidence_per_source(self):
        value = report()
        self.assertEqual(value["schemaVersion"], 1)
        self.assertEqual(value["rulesVersion"], 2)
        self.assertNotIn("patchEvidenceVersion", value)
        for row in value["sources"]:
            with self.subTest(source=row["id"]):
                self.assertIs(type(row.get("patchEvidenceVersion")), int)
                self.assertEqual(row["patchEvidenceVersion"], 1)
        weekly.validate(json.loads(json.dumps(value)))

    def test_patch_evidence_version_is_optional_without_relabelling_old_reports(self):
        historical = report()
        for row in historical["sources"]:
            row.pop("patchEvidenceVersion", None)
        original = copy.deepcopy(historical)
        weekly.validate(historical)
        self.assertEqual(historical, original)
        current = copy.deepcopy(historical)
        current["sources"][0]["patchEvidenceVersion"] = 1
        weekly.validate(current)
        self.assertNotEqual(weekly.notification_impact(current), weekly.notification_impact(historical))
        self.assertEqual(weekly._align_proven_interval(weekly.notification_impact(historical), current),
                         weekly.notification_impact(current))
        self.assertNotEqual(weekly._content_marker(current), weekly._content_marker(historical))

    def test_patch_evidence_version_rejects_unknown_values_and_wrong_types(self):
        value = report()
        for version in (True, False, 0, 2, 1.0, "1", None, {}, []):
            invalid = copy.deepcopy(value)
            invalid["sources"][0]["patchEvidenceVersion"] = version
            with self.subTest(version=version), self.assertRaises(weekly.EvidenceError):
                weekly.validate(invalid)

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

    def test_unclassified_source_and_protocol_document_changes_are_not_no_impact(self):
        class ChangedPath(EvidenceClient):
            def __init__(self, name, patch):
                super().__init__()
                self.name, self.patch = name, patch
            def get(self, repository, suffix):
                value = super().get(repository, suffix)
                if suffix.startswith("/releases?"):
                    return [item for item in value if item["tag_name"] == "v1.0.0"]
                if suffix.startswith("/compare/"):
                    value["files"] = [{"filename": self.name, "status": "modified", "additions": 1,
                                       "deletions": 0, "patch": self.patch}]
                return value
        baseline = report(EvidenceClient(changed=False), at=NOW-dt.timedelta(days=7))
        for name, patch in (("src/index.ts", "+ changed implementation"),
                            ("README.md", "+ OneBot forward WebSocket authentication changed")):
            value = report(ChangedPath(name, patch), previous=baseline)
            with self.subTest(path=name):
                self.assertTrue(value["potentialImpact"])
                self.assertTrue(all(row["risk"] == "medium" for row in value["sources"]))
                self.assertTrue(all(row["summary"] != "本周无影响" for row in value["sources"]))
                self.assertTrue(all(any(item["path"] == name for item in row["changes"]["files"]) for row in value["sources"]))
        self.assertEqual(weekly.categories(""), [])
        for patch, risk in (("", "unknown"), ("+ " + "x" * 401, "unknown"),
                            ("+ Authentication and bearer token rotation changed", "medium"),
                            ("+ Configuration values changed", "high"),
                            ("+ configuration schema migration changed", "high")):
            value = report(ChangedPath("README.md", patch), previous=baseline)
            with self.subTest(document_patch=patch[:20]):
                self.assertTrue(all(row["potentialImpact"] and row["risk"] == risk for row in value["sources"]))

    def test_legacy_weekly_issue_is_updated_and_duplicate_formats_fail_closed(self):
        value = report()
        api = IssueApi()
        old = "<!-- qpet-upstream-weekly:" + value["week"] + " -->"
        api.items = [{"number": 57, "body": old + "\n旧周报", "user": {
            "login": "github-actions[bot]", "id": 41898282, "type": "Bot"}}]
        outcome = weekly.sync_issue(api, value, AFTER)
        self.assertEqual(outcome, {"status": "updated", "number": 57,
                                 "url": "https://github.com/48ytw4q7zg-sudo/Q-PET/issues/57"})
        self.assertFalse(any(method == "POST" for method, _, _ in api.calls))
        api.items.append({"number": 58, "body": old, "user": api.items[0]["user"]})
        api.calls.clear()
        with self.assertRaises(weekly.EvidenceError):
            weekly.sync_issue(api, value, AFTER)
        self.assertFalse(any(method in {"POST", "PATCH"} for method, _, _ in api.calls))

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

    def test_unchanged_impact_does_not_notify_again_after_the_week_or_controller_changes(self):
        value = report()
        api = IssueApi()
        first = weekly.sync_issue(api, value, AFTER)
        api.items[0]["state"] = "closed"
        for days in (7, 14, 21):
            later = next_week(value, days)
            weekly.validate(later)
            self.assertIn(later["week"], weekly.render(later))
            outcome = weekly.sync_issue(api, later, "d" * 40)
            self.assertEqual(outcome["status"], "unchanged")
            self.assertEqual(outcome["number"], first["number"])
        self.assertEqual(sum(method == "POST" for method, _, _ in api.calls), 1)
        self.assertFalse(any(method == "PATCH" for method, _, _ in api.calls))
        self.assertEqual(api.items[0]["state"], "closed")

    def test_real_collector_baseline_convergence_does_not_repeat_unchanged_component_risks(self):
        baseline = report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))
        first = report(previous=baseline)
        later = report(previous=first, at=NOW + dt.timedelta(days=7))
        self.assertEqual(first["sources"][:6], later["sources"][:6])
        self.assertEqual([row["headCommit"] for row in first["sources"]],
                         [row["headCommit"] for row in later["sources"]])
        self.assertTrue(first["sources"][6]["potentialImpact"])
        self.assertFalse(later["sources"][6]["potentialImpact"])
        api = IssueApi()
        original = weekly.sync_issue(api, first, AFTER)
        outcome = weekly.sync_issue(api, later, "c" * 40)
        self.assertEqual(outcome["status"], "unchanged")
        self.assertEqual(outcome["number"], original["number"])
        self.assertEqual(sum(method == "POST" for method, _, _ in api.calls), 1)

    def test_metadata_only_head_progress_does_not_repeat_complete_unchanged_impact(self):
        class NewHead(EvidenceClient):
            def get(self, repository, suffix):
                value = super().get(repository, suffix.replace("?ref=" + "c" * 40, "?ref=" + AFTER))
                if unquote(urlsplit(suffix).path) == "/commits/release/docs":
                    value["sha"] = "c" * 40
                if suffix.startswith("/compare/"):
                    value["ahead_by"] += 1
                return value
        baseline = report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))
        first = report(previous=baseline)
        later = report(NewHead(), previous=first, at=NOW + dt.timedelta(days=7))
        self.assertTrue(first["complete"] and later["complete"])
        self.assertNotEqual(first["sources"][0]["headCommit"], later["sources"][0]["headCommit"])
        api = IssueApi()
        weekly.sync_issue(api, first, AFTER)
        self.assertEqual(weekly.sync_issue(api, later, "c" * 40)["status"], "unchanged")
        self.assertEqual(sum(method == "POST" for method, _, _ in api.calls), 1)

    def test_incomplete_comparison_keeps_head_identity_and_real_patch_changes_notify(self):
        original = report(EvidenceClient(truncated=True))
        later = next_week(original)
        for row in later["sources"]:
            row["headCommit"] = "c" * 40
            for document in row["documents"]:
                document["commit"] = "c" * 40
                document["url"] = document["url"].replace(AFTER, "c" * 40)
            for link in row["links"]:
                link["url"] = link["url"].replace(AFTER, "c" * 40)
        api = IssueApi()
        weekly.sync_issue(api, original, AFTER)
        self.assertEqual(weekly.sync_issue(api, later, "c" * 40)["status"], "created")

    def test_bounded_or_missing_code_patch_never_proves_head_only_progress_is_irrelevant(self):
        class PartialPatch(EvidenceClient):
            def __init__(self, patch_text):
                super().__init__()
                self.patch_text = patch_text
            def get(self, repository, suffix):
                value = super().get(repository, suffix)
                if suffix.startswith("/compare/"):
                    value["files"] = [{"filename": "src/index.ts", "status": "modified", "additions": 2,
                                       "deletions": 1, "patch": self.patch_text}]
                return value
        baseline = report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))
        for patch_text in ("", "+ " + "x" * 900):
            with self.subTest(patch_length=len(patch_text)):
                first = report(PartialPatch(patch_text), previous=baseline)
                self.assertTrue(first["complete"])
                self.assertFalse(first["sources"][0]["changes"]["truncated"])
                later = next_week(first)
                row = later["sources"][0]
                row["headCommit"] = "c" * 40
                for document in row["documents"]:
                    document["commit"] = "c" * 40
                    document["url"] = document["url"].replace(AFTER, "c" * 40)
                for link in row["links"]:
                    link["url"] = link["url"].replace(AFTER, "c" * 40)
                api = IssueApi()
                weekly.sync_issue(api, first, AFTER)
                self.assertEqual(weekly.sync_issue(api, later, "c" * 40)["status"], "created")
        baseline = report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))
        original = report(previous=baseline)
        later = next_week(original)
        later["sources"][0]["changes"]["files"][0]["patch"] = "+ materially different license requirement"
        api = IssueApi()
        weekly.sync_issue(api, original, AFTER)
        self.assertEqual(weekly.sync_issue(api, later, "c" * 40)["status"], "created")

    def test_lossy_patch_cleaning_cannot_suppress_a_real_source_change(self):
        class ProtocolPatch(EvidenceClient):
            def __init__(self, raw_patch, head=AFTER):
                super().__init__()
                self.raw_patch, self.head = raw_patch, head

            def get(self, repository, suffix):
                value = super().get(repository, suffix.replace("?ref=" + self.head, "?ref=" + AFTER))
                if repository == "LuckyLilliaDev/LuckyLilliaBot":
                    if unquote(urlsplit(suffix).path) == "/commits/release/docs":
                        value["sha"] = self.head
                    if suffix.startswith("/compare/"):
                        value["files"] = [{"filename": "src/onebot/router.py", "status": "modified",
                                           "additions": 1, "deletions": 0, "patch": self.raw_patch}]
                return value

        baseline = report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))
        first = report(ProtocolPatch('+\troute = "session"\n'), previous=baseline)
        # Preserved tabs and newlines are complete evidence, not sanitization loss.
        self.assertTrue(first["complete"])
        original_patch = first["sources"][0]["changes"]["files"][0]["patch"]
        for removed in ("\u200b", "\u2060", "\x00", "\x7f", "\u200b" * 401):
            with self.subTest(codepoint=ord(removed[0]), count=len(removed)):
                api = IssueApi()
                weekly.sync_issue(api, first, AFTER)
                previous = first
                for count, head in ((1, "c" * 40), (2, "d" * 40)):
                    raw_patch = '+\troute = "sess' + removed * count + 'ion"\n'
                    later = json.loads(json.dumps(report(ProtocolPatch(raw_patch, head), previous=previous,
                                                         at=NOW + dt.timedelta(days=7 * count))))
                    weekly.validate(later)
                    self.assertEqual(later["sources"][0]["changes"]["files"][0]["patch"], original_patch)
                    # Two distinct literal values must not collapse to the same
                    # notice, even when both sanitized excerpts look complete.
                    self.assertEqual(weekly.sync_issue(api, later, head, previous=previous)["status"], "created")
                    self.assertFalse(later["complete"])
                    self.assertTrue(later["sources"][0]["uncertainty"])
                    previous = later
                self.assertEqual(weekly.sync_issue(api, next_week(later), "e" * 40, previous=later)["status"], "unchanged")
                self.assertEqual(sum(method == "POST" for method, _, _ in api.calls), 3)
                self.assertFalse(any(method == "PATCH" for method, _, _ in api.calls))

    def test_legacy_notice_archive_proves_impact_before_baseline_convergence_is_suppressed(self):
        baseline = report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))
        first = report(previous=baseline)
        later = report(previous=first, at=NOW + dt.timedelta(days=7))
        class ArchivedIssueApi(IssueApi):
            def request(self, method, path, body=None, **kwargs):
                if method == "GET" and path == "/contents/third_party/upstream-status.json?ref=" + AFTER:
                    self.calls.append((method, path, None))
                    data = {"schemaVersion": 1, "lastAttempt": {"status": "ok"}, "weekly": first}
                    return {"encoding": "base64", "content": base64.b64encode(json.dumps(data).encode()).decode()}
                return super().request(method, path, body, **kwargs)
        api = ArchivedIssueApi()
        weekly.sync_issue(api, first, AFTER)
        api.items[0]["body"] = "\n".join(line for line in api.items[0]["body"].splitlines()
            if not line.startswith(("<!-- qpet-upstream-impact:", "<!-- qpet-upstream-observation:"))) + "\n"
        original_body = api.items[0]["body"]
        api.calls.clear()
        for days in (7, 14):
            self.assertEqual(weekly.sync_issue(api, next_week(later, days - 7), "c" * 40)["status"], "unchanged")
        self.assertEqual(api.items[0]["body"], original_body)
        self.assertTrue(all(method == "GET" for method, _, _ in api.calls))
        first["sources"][0]["validation"].append("Changed archive content cannot prove the original notice.")
        with self.assertRaisesRegex(weekly.EvidenceError, "original report"):
            weekly.sync_issue(api, next_week(later), "d" * 40)

    def test_invalid_impact_marker_fails_without_notification_writes(self):
        value = report()
        for marker in ('{"rulesVersion":true,"sources":{}}', '{"rulesVersion":2,"sources":{"outside":"bad"}}'):
            for version in (1, 2, 3, 4):
                api = IssueApi()
                weekly.sync_issue(api, value, AFTER)
                api.items[0]["body"] = "\n".join("<!-- qpet-upstream-impact:v" + str(version) + " " + marker + " -->"
                    if line.startswith("<!-- qpet-upstream-impact:") else line
                    for line in api.items[0]["body"].splitlines())
                api.calls.clear()
                with self.subTest(marker=marker, version=version), self.assertRaises(weekly.EvidenceError):
                    weekly.sync_issue(api, next_week(value), "c" * 40)
                self.assertTrue(all(method == "GET" for method, _, _ in api.calls))

    def test_changed_risk_source_or_verification_advice_notifies_in_a_later_week(self):
        first = report()
        changed_risk = report(EvidenceClient(truncated=True), at=NOW + dt.timedelta(days=7))
        changed_source = json.loads(json.dumps(next_week(first)).replace(AFTER, "d" * 40))
        changed_advice = next_week(first)
        changed_advice["sources"][0]["validation"].append("Review the updated protocol contract before applying this source.")
        for change, value in (("risk", changed_risk), ("source", changed_source), ("advice", changed_advice)):
            with self.subTest(change=change):
                weekly.validate(value)
                api = IssueApi()
                original = weekly.sync_issue(api, first, AFTER)
                outcome = weekly.sync_issue(api, value, "d" * 40)
                self.assertEqual(outcome["status"], "created")
                self.assertNotEqual(outcome["number"], original["number"])
                self.assertEqual(sum(method == "POST" for method, _, _ in api.calls), 2)

    def test_legacy_content_fingerprint_suppresses_cross_week_duplicates_without_migration_writes(self):
        value = report()
        for legacy_marker in (False, True):
            with self.subTest(legacy_marker=legacy_marker):
                api = IssueApi()
                original = weekly.sync_issue(api, value, AFTER)
                body = "\n".join(line for line in api.items[0]["body"].splitlines()
                                 if not line.startswith("<!-- qpet-upstream-impact:")) + "\n"
                if legacy_marker:
                    body = body.replace(weekly.issue_marker(value["week"]), "<!-- qpet-upstream-weekly:" + value["week"] + " -->", 1)
                api.items[0]["body"] = body
                self.assertEqual(weekly.sync_issue(api, value, AFTER)["status"], "unchanged")
                later = weekly.sync_issue(api, next_week(value), "d" * 40)
                self.assertEqual(later["status"], "unchanged")
                self.assertEqual(later["number"], original["number"])
                self.assertEqual(sum(method == "POST" for method, _, _ in api.calls), 1)
                self.assertFalse(any(method == "PATCH" for method, _, _ in api.calls))
                self.assertEqual(api.items[0]["body"], body)

    def test_reverted_impact_is_compared_with_latest_notice_not_any_historical_match(self):
        original = report()
        changed = report(EvidenceClient(truncated=True), at=NOW + dt.timedelta(days=7))
        api = IssueApi()
        weekly.sync_issue(api, original, AFTER)
        second = weekly.sync_issue(api, changed, AFTER)
        reverted = weekly.sync_issue(api, next_week(original, 14), AFTER)
        self.assertEqual(reverted["status"], "created")
        self.assertNotEqual(reverted["number"], second["number"])
        self.assertEqual(sum(method == "POST" for method, _, _ in api.calls), 3)

    def test_current_week_correction_takes_precedence_over_matching_older_notice(self):
        original = report()
        api = IssueApi()
        weekly.sync_issue(api, original, AFTER)
        second = weekly.sync_issue(api, report(EvidenceClient(truncated=True), at=NOW + dt.timedelta(days=7)), AFTER)
        corrected = weekly.sync_issue(api, next_week(original), AFTER)
        self.assertEqual(corrected["status"], "updated")
        self.assertEqual(corrected["number"], second["number"])
        self.assertEqual(sum(method == "POST" for method, _, _ in api.calls), 2)
        self.assertEqual(sum(method == "PATCH" for method, _, _ in api.calls), 1)

    def test_historical_bot_identity_is_verified_before_suppressing_a_new_notice(self):
        original = report()
        for identity in (17, 41898282.0, "41898282", True, None):
            with self.subTest(identity=identity):
                api = IssueApi()
                weekly.sync_issue(api, original, AFTER)
                api.items[0]["user"]["id"] = identity
                api.calls.clear()
                with self.assertRaises(weekly.EvidenceError):
                    weekly.sync_issue(api, next_week(original), AFTER)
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

    def test_bot_login_with_wrong_identity_stops_without_any_issue_write(self):
        value = report()
        for identity in ({"login": "github-actions[bot]", "id": 17, "type": "Bot"},
                         {"login": "github-actions[bot]", "id": 41898282.0, "type": "Bot"},
                         {"login": "github-actions[bot]", "id": 41898282, "type": "User"},
                         {"login": "github-actions[bot]"}):
            api = IssueApi()
            api.items = [{"number": 7, "body": weekly.issue_marker(value["week"]), "user": identity}]
            with self.subTest(identity=identity), self.assertRaises(weekly.EvidenceError):
                weekly.sync_issue(api, value, AFTER)
            self.assertFalse(any(method in {"POST", "PATCH"} for method, _, _ in api.calls))

    def test_weekly_issue_author_id_requires_an_integer_for_both_marker_formats(self):
        value = report()
        for marker in (weekly.issue_marker(value["week"]), "<!-- qpet-upstream-weekly:" + value["week"] + " -->"):
            for identity in (41898282.0, "41898282", True, None):
                with self.subTest(marker=marker, identity=identity):
                    api = IssueApi()
                    api.items = [{"number": 57, "body": marker,
                                  "user": {"login": "github-actions[bot]", "id": identity, "type": "Bot"}}]
                    original = copy.deepcopy(api.items)
                    with self.assertRaises(weekly.EvidenceError):
                        weekly.sync_issue(api, value, AFTER)
                    self.assertTrue(all(method == "GET" for method, _, _ in api.calls))
                    self.assertEqual(api.items, original)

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

    def __init__(self):
        self.calls, self.items = [], []

    def request(self, method, path, body=None, **_kwargs):
        self.calls.append((method, path, copy.deepcopy(body)))
        if method == "GET" and path.startswith("/issues?"):
            return self.items
        if method == "POST" and path == "/issues":
            number = max([56] + [item["number"] for item in self.items]) + 1
            item = {"number": number, "body": body["body"], "user": {"login": "github-actions[bot]", "id": 41898282, "type": "Bot"}}
            self.items.append(item)
            return item
        if method == "PATCH" and path.startswith("/issues/"):
            item = next(item for item in self.items if path == "/issues/" + str(item["number"]))
            item.update(body)
            return item
        raise AssertionError((method, path, body))


class WeeklySemanticIssueTests(unittest.TestCase):
    @staticmethod
    def document_report(head, previous, at=NOW):
        class DocumentationHead(EvidenceClient):
            def __init__(self):
                super().__init__(changed=False)

            def get(self, repository, suffix):
                delegated = suffix.replace("?ref=" + head, "?ref=" + BEFORE) if repository == "Mai-with-u/docs" else suffix
                value = super().get(repository, delegated)
                if repository == "Mai-with-u/docs":
                    if unquote(urlsplit(suffix).path) == "/commits/release/docs":
                        value["sha"] = head
                    if suffix.startswith("/compare/"):
                        value["files"] = [{"filename": "docs/onebot-guide.md", "status": "modified",
                                           "additions": 1, "deletions": 0, "patch": '+ OneBot route = "session"\n'}]
                return value
        return report(DocumentationHead(), previous=previous, at=at)

    @classmethod
    def legacy_document_report(cls):
        warm = report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))
        historical = cls.document_report(AFTER, warm)
        for row in historical["sources"]:
            row.pop("patchEvidenceVersion", None)
        # Captured from the real 5ba6951 producer with a lost U+200B character.
        assert hashlib.sha256(json.dumps(historical, ensure_ascii=False, sort_keys=True).encode()).hexdigest() == \
            "9241a4210018bebc1908736b7d709f9d8d3140950577a0bde44abd3470b6716f"
        return historical

    @staticmethod
    def complete_report(client=None):
        warm = report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))
        return report(client, previous=warm)

    @staticmethod
    def moved_tip(value, days=7, source_id="llbot"):
        later = next_week(value, days)
        row = next(row for row in later["sources"] if row["id"] == source_id)
        head = row["headCommit"]
        row["headCommit"] = "d" * 40
        row["baseline"]["commit"] = "e" * 40
        row["defaultBranch"] = "release/renamed"
        row["changes"]["aheadBy"] += 1
        row["changes"]["additions"] += 20
        row["changes"]["deletions"] += 10
        for document in row["documents"]:
            document["commit"] = row["headCommit"]
            document["url"] = document["url"].replace(head, row["headCommit"])
        for link in row["links"]:
            link["url"] = link["url"].replace(head, row["headCommit"])
        weekly.validate(later)
        return later

    @staticmethod
    def legacy_api(value, *, impact_marker=True, legacy_marker=False):
        class ImmutableIssueApi(IssueApi):
            def __init__(self):
                super().__init__()
                self.observed = copy.deepcopy(value)

            def request(self, method, path, body=None, **kwargs):
                if method == "GET" and path == "/contents/third_party/upstream-status.json?ref=" + AFTER:
                    self.calls.append((method, path, body))
                    outer = {"schemaVersion": 1, "lastAttempt": {"status": "ok"}, "weekly": self.observed}
                    return {"encoding": "base64", "content": base64.b64encode(json.dumps(outer).encode()).decode()}
                return super().request(method, path, body, **kwargs)

        api = ImmutableIssueApi()
        weekly.sync_issue(api, value, AFTER)
        lines = [line for line in api.items[0]["body"].splitlines() if not line.startswith("<!-- qpet-upstream-impact:")]
        if impact_marker:
            old_impact = {key: item for key, item in value.items() if key not in {"week", "generatedAt", "baseCommit"}}
            digest = hashlib.sha256(json.dumps(old_impact, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            lines.insert(2, "<!-- qpet-upstream-impact:v1 sha256=" + digest + " -->")
        if legacy_marker:
            lines[0] = "<!-- qpet-upstream-weekly:" + value["week"] + " -->"
        api.items[0]["body"] = "\n".join(lines) + "\n"
        api.calls.clear()
        return api

    def test_complete_unchanged_impact_ignores_tip_links_and_aggregate_statistics(self):
        value = self.complete_report()
        # Both observations retain the same explicit unclassified-change risk.
        row = value["sources"][0]
        row["changes"]["returnedFiles"] += 1
        row["reasons"] = []
        weekly._assess(row)
        weekly.validate(value)
        original = copy.deepcopy(value)
        api = IssueApi()
        first = weekly.sync_issue(api, value, AFTER)
        stable = {key: item for key, item in value.items() if key not in {"generatedAt", "baseCommit"}}
        digest = hashlib.sha256(json.dumps(stable, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        self.assertIn("<!-- qpet-upstream-weekly-content:" + digest + " -->", api.items[0]["body"])
        api.items[0]["state"] = "closed"
        body = api.items[0]["body"]
        later = self.moved_tip(value)
        row = later["sources"][0]
        row["changes"]["returnedFiles"] += 1
        row["reasons"] = []
        weekly._assess(row)
        for release in [row["stable"]] + row["previews"]:
            release["url"] = release["url"].replace("/releases/tag/", "/tree/")
        weekly.validate(later)
        after = copy.deepcopy(later)
        outcome = weekly.sync_issue(api, later, "f" * 40)
        self.assertEqual((outcome["status"], outcome["number"]), ("unchanged", first["number"]))
        self.assertEqual(sum(method == "POST" for method, _, _ in api.calls), 1)
        self.assertFalse(any(method == "PATCH" for method, _, _ in api.calls))
        self.assertEqual((api.items[0]["state"], api.items[0]["body"]), ("closed", body))
        self.assertEqual(value, original)
        self.assertEqual(later, after)

    def test_code_patch_boundary_and_incomplete_evidence_keep_opaque_tip_identity(self):
        class BoundedEvidence(EvidenceClient):
            def __init__(self, kind):
                super().__init__(truncated=kind == "300-files")
                self.kind = kind

            def get(self, repository, suffix):
                if repository == weekly.SOURCES[0]["repository"] and suffix.startswith("/compare/"):
                    if self.kind == "compare-failure":
                        raise weekly.EvidenceError("temporary compare outage")
                    value = super().get(repository, suffix)
                    if type(self.kind) is int:
                        item = next(item for item in value["files"] if item["filename"] == "src/onebot/websocket.py")
                        item["patch"] = "+" * self.kind
                    elif self.kind == "9-files":
                        value["files"] += [{"filename": f"src/extra-{index}.py", "status": "modified",
                                            "additions": 1, "deletions": 0, "patch": "+ change"} for index in range(2)]
                    return value
                return super().get(repository, suffix)

        for kind in (399, 400, 401, 0, "9-files", "300-files", "compare-failure"):
            with self.subTest(evidence=kind):
                value = self.complete_report(BoundedEvidence(kind))
                if kind in (399, 400, 401):
                    # The producer historically leaves code truncation unmarked.
                    self.assertFalse(value["sources"][0]["uncertainty"])
                    self.assertFalse(value["sources"][0]["changes"]["truncated"])
                api = IssueApi()
                weekly.sync_issue(api, value, AFTER)
                outcome = weekly.sync_issue(api, self.moved_tip(value), "f" * 40)
                self.assertEqual(outcome["status"], "unchanged" if kind == 399 else "created")

    def test_source_order_does_not_change_the_semantic_notice(self):
        value = self.complete_report()
        later = next_week(value)
        later["sources"].reverse()
        weekly.validate(later)
        api = IssueApi()
        weekly.sync_issue(api, value, AFTER)
        self.assertEqual(weekly.sync_issue(api, later, "f" * 40)["status"], "unchanged")
        self.assertEqual(sum(method == "POST" for method, _, _ in api.calls), 1)

    def test_legacy_coverage_cannot_advance_baseline_or_drop_tip(self):
        for coverage in ("missing-file", "unflagged-300", "unknown", "behind", "diverged"):
            with self.subTest(coverage=coverage):
                value = self.complete_report()
                row = next(row for row in value["sources"] if row["id"] == "maibot-docs")
                if coverage == "missing-file":
                    row["changes"]["relevantCount"] += 1
                    row["changes"]["returnedFiles"] += 1
                elif coverage == "unflagged-300":
                    row["changes"]["returnedFiles"] = 300
                else:
                    row["changes"]["status"] = coverage
                row["reasons"] = []
                weekly._assess(row)
                weekly.validate(value)
                recovered = report(previous=value, at=NOW + dt.timedelta(days=7))
                current = next(row for row in recovered["sources"] if row["id"] == "maibot-docs")
                self.assertEqual(current["baseline"]["commit"], BEFORE)
                later = self.moved_tip(value, source_id="maibot-docs")
                later["sources"][-1]["baseline"] = copy.deepcopy(row["baseline"])
                api = IssueApi()
                weekly.sync_issue(api, value, AFTER)
                self.assertEqual(weekly.sync_issue(api, later, "f" * 40)["status"], "created")

    def test_actual_patch_path_release_and_validation_changes_still_notify(self):
        for change in ("patch-tail", "path", "previous-path", "file-counts", "document", "release-summary", "release-commit", "validation"):
            with self.subTest(change=change):
                value = self.complete_report()
                old_file = next(item for item in value["sources"][0]["changes"]["files"] if item["path"] == "src/onebot/websocket.py")
                old_file["patch"] = "+ " + "x" * 300 + "old tail"
                later = self.moved_tip(value)
                row = later["sources"][0]
                item = next(item for item in row["changes"]["files"] if item["path"] == "src/onebot/websocket.py")
                if change == "patch-tail":
                    item["patch"] = "+ " + "x" * 300 + "new tail"
                elif change == "path":
                    item["path"] = "src/onebot/renamed_websocket.py"
                elif change == "previous-path":
                    item["previousPath"] = "src/onebot/older_websocket.py"
                elif change == "file-counts":
                    item["additions"] += 1
                elif change == "document":
                    row["documents"][0]["excerpt"] += " Changed protocol guidance."
                elif change == "release-summary":
                    row["previews"][0]["summary"] += " Revised migration requirement."
                elif change == "release-commit":
                    row["previews"][0]["commit"] = "f" * 40
                else:
                    row["validation"].append("Check the new forward WebSocket contract.")
                weekly.validate(later)
                api = IssueApi()
                first = weekly.sync_issue(api, value, AFTER)
                outcome = weekly.sync_issue(api, later, "f" * 40)
                self.assertEqual(outcome["status"], "created")
                self.assertNotEqual(outcome["number"], first["number"])
                self.assertEqual(weekly.sync_issue(api, later, "f" * 40)["status"], "unchanged")

    def test_legacy_notice_uses_authenticated_original_for_semantic_comparison(self):
        value = self.complete_report()
        for impact_marker, legacy_marker in ((True, False), (False, False), (False, True)):
            for days in (0, 7):
                with self.subTest(impact_marker=impact_marker, legacy_marker=legacy_marker, days=days):
                    api = self.legacy_api(value, impact_marker=impact_marker, legacy_marker=legacy_marker)
                    body = api.items[0]["body"]
                    later = next_week(value, days)
                    # Old producers did not prove that patch cleaning was
                    # lossless. Metadata can migrate quietly at the same SHAs.
                    later["sources"][0]["changes"]["aheadBy"] += 1
                    later["generatedAt"] = (NOW + dt.timedelta(days=days, hours=2)).isoformat()
                    outcome = weekly.sync_issue(api, later, "f" * 40)
                    self.assertEqual(outcome["status"], "unchanged")
                    self.assertEqual(api.items[0]["body"], body)
                    self.assertTrue(any("/contents/third_party/upstream-status.json?ref=" + AFTER == path for _, path, _ in api.calls))
                    self.assertTrue(all(method == "GET" for method, _, _ in api.calls))
                    # Semantic equality must not span a recorded recovery.
                    state = {"schemaVersion": 1, "lastClearAt": (NOW + dt.timedelta(hours=1)).isoformat()}
                    recurring = weekly.sync_issue(api, later, "f" * 40, notification_state=state)
                    self.assertEqual(recurring["status"], "updated" if days == 0 else "created")

    def test_legacy_semantic_comparison_rejects_changed_or_future_original_report(self):
        value = self.complete_report()
        for failure in ("digest", "future"):
            with self.subTest(failure=failure):
                api = self.legacy_api(value)
                if failure == "digest":
                    api.observed["sources"][0]["documents"][0]["excerpt"] += " altered evidence"
                else:
                    api.observed["generatedAt"] = (NOW + dt.timedelta(hours=1)).isoformat()
                weekly.validate(api.observed)
                original = copy.deepcopy(api.items)
                with self.assertRaises(weekly.EvidenceError):
                    weekly.sync_issue(api, self.moved_tip(value, days=0), "f" * 40)
                self.assertEqual(api.items, original)
                self.assertTrue(all(method == "GET" for method, _, _ in api.calls))

    def test_both_concurrent_v2_formats_require_identity_for_quiet_migration(self):
        # Captured from 9defa65 and 5ba6951 for the same complete_report fixture.
        per_source = {"rulesVersion": 2, "sources": {
            "astrbot": "28d8705a7628b01b62db59446df91d5327153df5ed415b502fd1669a9521d598",
            "llbot": "be0e7e759954cdd0d6c7d5936ddc1e25508b8bf817bf583a775bd915b676e7c1",
            "llbot-docs": "1f614ea07349d6c32053dcdfc193830762c8f8989c33ed33e518ecd488ad2e09",
            "maiOneBot": "298b8ac2e8eef71d38c8035f5e401b075a2f4c1c4f68c9be452fd41aa7764a53",
            "maibot": "f646ee81e34176924595f570f30c364edaedf0e03ebb92de3ab642f3d65c4f2a",
            "maibot-docs": "17991b4b54abc1c327dc6e121215d0a595fc6fa4ebcc0c17d5c972a86fd0ce2a",
            "ntqq": "d0a6056068c0b68ecb7147ef47490a9ed477cfe5654fdbccf39efe2adc333b0b",
            "onebot11": "03f18d458894ebc410fbfcd3fc759f4863ec6bf20ffafcf6174573b48e8b13bc"}}
        for payload in ("sha256=b2301432e46bf4fb94bcc8e5f39c23fb8ec90a5163569bd48422b738c335bcd4",
                        json.dumps(per_source, sort_keys=True, separators=(",", ":"))):
            with self.subTest(format="sha256" if payload.startswith("sha256") else "per-source"):
                value = self.complete_report()
                # These captured old markers predate the producer proof field.
                for row in value["sources"]:
                    row.pop("patchEvidenceVersion", None)
                self.assertEqual(hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
                                 "3c7ac0ba4b5c5e3f5af1fe4c5402a2abeca8b3dcb8c80b9b294f59635a29f274")
                api = self.legacy_api(value, impact_marker=False)
                lines = api.items[0]["body"].splitlines()
                lines.insert(2, "<!-- qpet-upstream-impact:v2 " + payload + " -->")
                api.items[0]["body"] = "\n".join(lines) + "\n"
                original = copy.deepcopy(api.items)
                self.assertEqual(weekly.sync_issue(api, next_week(value), "f" * 40)["status"], "unchanged")
                self.assertEqual(api.items, original)
                self.assertTrue(all(method == "GET" for method, _, _ in api.calls))
                self.assertTrue(any("/contents/third_party/upstream-status.json?ref=" + AFTER == path for _, path, _ in api.calls))
                later = self.moved_tip(value)
                self.assertEqual(weekly.sync_issue(api, later, "f" * 40)["status"], "created")
                self.assertEqual(weekly.sync_issue(api, next_week(later), "e" * 40)["status"], "unchanged")
                self.assertEqual(sum(method == "POST" for method, _, _ in api.calls), 1)

    def test_authenticated_legacy_cleaned_patch_does_not_prove_cross_head_equivalence(self):
        class ProtocolPatch(EvidenceClient):
            def __init__(self, patch_text, head=AFTER):
                super().__init__()
                self.patch_text, self.head = patch_text, head

            def get(self, repository, suffix):
                value = super().get(repository, suffix.replace("?ref=" + self.head, "?ref=" + AFTER))
                if repository == weekly.SOURCES[0]["repository"]:
                    if unquote(urlsplit(suffix).path) == "/commits/release/docs":
                        value["sha"] = self.head
                    if suffix.startswith("/compare/"):
                        value["files"] = [{"filename": "src/onebot/router.py", "status": "modified",
                                           "additions": 1, "deletions": 0, "patch": self.patch_text}]
                return value

        warm = report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))
        old = report(ProtocolPatch('+ route = "sess\u200bion"\n'), previous=warm)
        # Reconstruct the valid record the former producer persisted: the Cf
        # character was removed without recording uncertainty or truncation.
        row = old["sources"][0]
        row["uncertainty"], row["reasons"] = [], []
        weekly._assess(row)
        old["complete"] = all(not source["uncertainty"] for source in old["sources"])
        for source in old["sources"]:
            source.pop("patchEvidenceVersion", None)
        weekly.validate(old)
        current = report(ProtocolPatch('+ route = "session"\n', "c" * 40),
                         previous=old, at=NOW + dt.timedelta(days=7))
        self.assertEqual(row["changes"]["files"], current["sources"][0]["changes"]["files"])
        self.assertNotEqual(row["headCommit"], current["sources"][0]["headCommit"])
        self.assertFalse(current["sources"][0]["uncertainty"])
        for previous in (None, old):
            with self.subTest(previous_notes=previous is not None):
                api = self.legacy_api(old)
                self.assertEqual(weekly.sync_issue(api, current, "e" * 40, previous=previous)["status"], "created")
                # Once the new producer has established v3, clean equivalent
                # evidence can still advance without repeated notices.
                later = self.moved_tip(current)
                self.assertEqual(weekly.sync_issue(api, later, "f" * 40, previous=current)["status"], "unchanged")
                self.assertEqual(sum(method == "POST" for method, _, _ in api.calls), 1)

    def test_new_consumer_does_not_promote_unproven_old_producer_evidence(self):
        old = self.legacy_document_report()
        current = self.document_report("d" * 40, old, NOW + dt.timedelta(days=7))
        for previous in (None, old):
            with self.subTest(previous_notes=previous is not None):
                api = IssueApi()
                weekly.sync_issue(api, old, AFTER)
                self.assertEqual(weekly.sync_issue(api, current, "e" * 40, previous=previous)["status"], "created")
                self.assertEqual(sum(method == "POST" for method, _, _ in api.calls), 2)
                self.assertIn("<!-- qpet-upstream-impact:v4 ", api.items[-1]["body"])

    def test_real_v3_notice_does_not_prove_cross_head_equivalence(self):
        old = self.legacy_document_report()
        current = self.document_report("d" * 40, old, NOW + dt.timedelta(days=7))
        # Actual 87c57e3 v3 output for the exact 5ba6951 document report above.
        marker = '<!-- qpet-upstream-impact:v3 {"rulesVersion":2,"sources":{"maibot-docs":"634410833ae599b130d741f76cf7e0ae9fade73c44fb4830f968aa9a4d2b6358"}} -->'
        for previous in (None, old):
            with self.subTest(previous_notes=previous is not None):
                api = self.legacy_api(old, impact_marker=False)
                api.items[0]["body"] += marker + "\n"
                self.assertEqual(weekly.sync_issue(api, current, "e" * 40, previous=previous)["status"], "created")
                self.assertTrue(any(path == "/contents/third_party/upstream-status.json?ref=" + AFTER for _, path, _ in api.calls))

    def test_same_immutable_interval_can_gain_proof_without_repeating_a_notice(self):
        old = self.legacy_document_report()
        current = self.document_report(AFTER, old, NOW + dt.timedelta(days=7))
        for legacy in (False, True):
            for previous in (None, old):
                with self.subTest(legacy=legacy, previous_notes=previous is not None):
                    api = self.legacy_api(old) if legacy else IssueApi()
                    if not legacy:
                        weekly.sync_issue(api, old, AFTER)
                    api.items[0]["state"] = "closed"
                    before = copy.deepcopy(api.items)
                    api.calls.clear()
                    old_bytes, current_bytes = json.dumps(old, sort_keys=True), json.dumps(current, sort_keys=True)
                    self.assertEqual(weekly.sync_issue(api, current, "e" * 40, previous=previous)["status"], "unchanged")
                    self.assertEqual(api.items, before)
                    self.assertTrue(all(method == "GET" for method, _, _ in api.calls))
                    self.assertEqual(json.dumps(old, sort_keys=True), old_bytes)
                    self.assertEqual(json.dumps(current, sort_keys=True), current_bytes)
                    changed = copy.deepcopy(current)
                    changed["sources"][-1]["validation"].append("Verify the changed OneBot contract.")
                    self.assertEqual(weekly.sync_issue(api, changed, "f" * 40, previous=previous)["status"], "created")

    def test_proven_complete_source_still_ignores_unrelated_head_progress(self):
        warm = report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))
        first = self.document_report(AFTER, warm)
        later = self.document_report("d" * 40, first, NOW + dt.timedelta(days=7))
        api = IssueApi()
        weekly.sync_issue(api, first, AFTER)
        self.assertEqual(weekly.sync_issue(api, later, "e" * 40, previous=first)["status"], "unchanged")
        self.assertEqual(sum(method == "POST" for method, _, _ in api.calls), 1)

    def test_unknown_mixed_or_malformed_impact_versions_are_rejected(self):
        value = self.complete_report()
        payload = '{"rulesVersion":2,"sources":{}}'
        for markers in (
            ["<!-- qpet-upstream-impact:v5 " + payload + " -->"],
            ["<!-- qpet-upstream-impact:v1 sha256=" + "a" * 64 + " -->", "<!-- qpet-upstream-impact:v4 " + payload + " -->"],
            ["<!-- qpet-upstream-impact:v3 " + payload + " -->", "<!-- qpet-upstream-impact:v4 " + payload + " -->"],
            ["<!-- qpet-upstream-impact:v4 {broken} -->"],
        ):
            with self.subTest(markers=markers):
                api = IssueApi()
                weekly.sync_issue(api, value, AFTER)
                lines = [line for line in api.items[0]["body"].splitlines() if not line.startswith("<!-- qpet-upstream-impact:")]
                api.items[0]["body"] = "\n".join(lines[:2] + markers + lines[2:]) + "\n"
                api.calls.clear()
                with self.assertRaises(weekly.EvidenceError):
                    weekly.sync_issue(api, next_week(value), "e" * 40)
                self.assertTrue(all(method == "GET" for method, _, _ in api.calls))


class WeeklyNotificationRecoveryTests(unittest.TestCase):
    """Exercise collection/publication/notification boundaries across restarts."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "deploy").mkdir()
        (self.root / "deploy/components.lock.json").write_text(json.dumps(lock()), encoding="utf-8")
        self.path = self.root / "report.json"
        self.latest = {"schemaVersion": 1, "lastAttempt": {"status": "ok"},
                       "weekly": report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))}

        class PublishedIssueApi(IssueApi):
            def __init__(self):
                super().__init__()
                self.reports = {}
                self.parents = {}
                self.tip = None

            def request(self, method, path, body=None, **kwargs):
                if method == "GET" and path == "/git/ref/notes/qpet-upstream-status":
                    return {"ref": "refs/notes/qpet-upstream-status", "object": {"type": "commit", "sha": self.tip}}
                if method == "GET" and path.startswith("/git/commits/"):
                    commit = path.rsplit("/", 1)[-1]
                    return {"sha": commit, "tree": {"sha": BEFORE}, "parents": self.parents[commit]}
                if method == "GET" and path.startswith("/contents/third_party/upstream-status.json?ref="):
                    value = self.reports[path.rsplit("=", 1)[-1]]
                    return {"encoding": "base64", "content": base64.b64encode(json.dumps(value).encode()).decode()}
                return super().request(method, path, body, **kwargs)

        self.api = PublishedIssueApi()

    def publish(self, at, *, outage):
        class PartialOutage(EvidenceClient):
            def get(self, repository, suffix):
                if outage and repository == "LuckyLilliaDev/LuckyLilliaBot":
                    raise weekly.EvidenceError("connection unavailable")
                return super().get(repository, suffix)

        actual_collect = weekly.collect
        self.path.write_text(json.dumps(self.latest), encoding="utf-8")
        with patch.object(sys, "argv", ["weekly_report", "--repo", str(self.root), "--report", str(self.path)]), \
                patch.dict(os.environ, {"GH_TOKEN": "fixture"}), \
                patch.object(workflow, "policy_at", return_value={"enabled": True, "repository": self.api.repository}), \
                patch.object(workflow, "report_at", return_value=copy.deepcopy(self.latest)), \
                patch.object(workflow, "git", return_value=BEFORE), \
                patch.object(weekly, "PublicClient", return_value=PartialOutage(changed=False)), \
                patch.object(weekly, "collect", side_effect=lambda *args, **kwargs: actual_collect(*args, **kwargs, at=at)), \
                patch("builtins.print"):
            self.assertEqual(weekly.main(), 0)
        self.latest = json.loads(self.path.read_text("utf-8"))
        weekly.validate(self.latest["weekly"])
        # Publication happens before the separate notification job; retain an
        # immutable copy exactly as the real notes report payload does.
        commit = hashlib.sha1(json.dumps(self.latest, sort_keys=True).encode()).hexdigest()
        self.api.reports[commit] = copy.deepcopy(self.latest)
        self.api.parents[commit] = [{"sha": self.api.tip}] if self.api.tip is not None else []
        self.api.tip = commit
        return commit

    def notify(self, commit):
        with patch.object(workflow, "policy_at", return_value={"enabled": True, "repository": self.api.repository}), \
                patch.object(workflow, "GitHub", return_value=self.api), patch("builtins.print") as printed:
            workflow.notify_weekly(self.root, commit)
        return json.loads(printed.call_args.args[0])["notification"]

    def test_recovered_source_failure_notifies_again_after_a_no_impact_week(self):
        first = self.publish(NOW, outage=True)
        original = self.notify(first)
        self.api.items[0]["state"] = "closed"
        old_body = self.api.items[0]["body"]
        clear = self.publish(NOW + dt.timedelta(days=7), outage=False)
        self.assertFalse(self.latest["weekly"]["potentialImpact"])
        self.assertEqual(self.notify(clear)["status"], "not-needed")
        self.assertEqual(self.api.items[0]["body"], old_body)
        recurring = self.publish(NOW + dt.timedelta(days=14), outage=True)
        result = self.notify(recurring)
        self.assertEqual(result["status"], "created")
        self.assertNotEqual(result["number"], original["number"])
        self.assertEqual(self.api.items[0]["state"], "closed")
        unchanged = self.publish(NOW + dt.timedelta(days=21), outage=True)
        self.assertEqual(self.notify(unchanged)["status"], "unchanged")
        self.assertEqual(sum(method == "POST" for method, _, _ in self.api.calls), 2)

    def test_reappearance_survives_publication_before_failed_notification_and_same_week_recheck(self):
        original = self.notify(self.publish(NOW, outage=True))
        self.notify(self.publish(NOW + dt.timedelta(days=7), outage=False))
        self.publish(NOW + dt.timedelta(days=14), outage=True)  # notification job failed before its first write
        retried = self.publish(NOW + dt.timedelta(days=14, hours=1), outage=True)
        result = self.notify(retried)
        self.assertEqual(result["status"], "created")
        self.assertNotEqual(result["number"], original["number"])
        self.assertEqual(self.notify(retried)["status"], "unchanged")
        self.assertEqual(sum(method == "POST" for method, _, _ in self.api.calls), 2)

    def test_one_source_recovery_survives_failed_notification_while_another_risk_remains(self):
        actual_get = EvidenceClient.get
        def persistent_second_source(client, repository, suffix):
            if repository == "AstrBotDevs/AstrBot":
                raise weekly.EvidenceError("An unchanged second source remains unavailable.")
            return actual_get(client, repository, suffix)
        with patch.object(EvidenceClient, "get", new=persistent_second_source):
            first = self.notify(self.publish(NOW, outage=True))
            partial = self.publish(NOW + dt.timedelta(days=7), outage=False)
            self.assertTrue(self.latest["weekly"]["potentialImpact"])
            self.assertEqual(self.notify(partial)["status"], "unchanged")
            self.assertIsNone(self.latest["weeklyNotification"]["lastClearAt"])
            self.publish(NOW + dt.timedelta(days=14), outage=True)  # publication succeeded; notification failed
            retried = self.publish(NOW + dt.timedelta(days=14, hours=1), outage=True)
            result = self.notify(retried)
            self.assertEqual(result["status"], "created")
            self.assertNotEqual(result["number"], first["number"])
            self.assertEqual(self.notify(retried)["status"], "unchanged")
            next_observation = self.publish(NOW + dt.timedelta(days=21), outage=True)
            self.assertEqual(self.notify(next_observation)["status"], "unchanged")
            self.assertEqual(sum(method == "POST" for method, _, _ in self.api.calls), 2)

    def test_same_week_recovery_updates_once_and_retains_closed_issue_state(self):
        original = self.notify(self.publish(NOW, outage=True))
        self.api.items[0]["state"] = "closed"
        self.notify(self.publish(NOW + dt.timedelta(hours=1), outage=False))
        recurring = self.publish(NOW + dt.timedelta(hours=2), outage=True)
        corrected = self.notify(recurring)
        self.assertEqual((corrected["status"], corrected["number"]), ("updated", original["number"]))
        self.assertEqual(self.notify(recurring)["status"], "unchanged")
        self.assertEqual(self.api.items[0]["state"], "closed")
        self.assertEqual(sum(method == "PATCH" for method, _, _ in self.api.calls), 1)

    def test_legacy_notice_without_impact_marker_uses_its_immutable_observation(self):
        original = self.notify(self.publish(NOW, outage=True))
        self.api.items[0]["body"] = "\n".join(
            line for line in self.api.items[0]["body"].splitlines()
            if not line.startswith("<!-- qpet-upstream-impact:")) + "\n"
        self.api.items[0]["body"] = self.api.items[0]["body"].replace(
            weekly.issue_marker(self.latest["weekly"]["week"]),
            "<!-- qpet-upstream-weekly:" + self.latest["weekly"]["week"] + " -->", 1)
        self.assertEqual(self.notify(self.publish(NOW + dt.timedelta(days=7), outage=True))["status"], "unchanged")
        self.notify(self.publish(NOW + dt.timedelta(days=14), outage=False))
        result = self.notify(self.publish(NOW + dt.timedelta(days=21), outage=True))
        self.assertEqual(result["status"], "created")
        self.assertNotEqual(result["number"], original["number"])

    def test_reappearing_issue_lost_acknowledgement_is_read_back_without_duplicate(self):
        self.notify(self.publish(NOW, outage=True))
        self.notify(self.publish(NOW + dt.timedelta(days=7), outage=False))
        recurring = self.publish(NOW + dt.timedelta(days=14), outage=True)
        request = self.api.request

        def lose_ack(method, path, body=None, **kwargs):
            result = request(method, path, body, **kwargs)
            if method == "POST" and path == "/issues":
                error = workflow.WorkflowError("Lost create acknowledgement")
                error.uncertain = True
                raise error
            return result

        with patch.object(self.api, "request", side_effect=lose_ack):
            self.assertEqual(self.notify(recurring)["status"], "created")
        self.assertEqual(self.notify(recurring)["status"], "unchanged")
        self.assertEqual(sum(method == "POST" for method, _, _ in self.api.calls), 2)

    def test_future_or_invalid_continuity_state_cannot_suppress_notifications(self):
        commit = self.publish(NOW, outage=True)
        for state in ({"schemaVersion": True, "lastClearAt": None},
                      {"schemaVersion": 1, "lastClearAt": "not-a-date"},
                      {"schemaVersion": 1, "lastClearAt": (NOW + dt.timedelta(days=1)).isoformat()}):
            with self.subTest(state=state):
                self.api.reports[commit]["weeklyNotification"] = state
                with self.assertRaises(weekly.EvidenceError):
                    self.notify(commit)
                self.assertFalse(self.api.items)

    def test_invalid_or_unbounded_source_continuity_cannot_suppress_notifications(self):
        commit = self.publish(NOW, outage=True)
        for state in ({"schemaVersion": True, "clearedAtBySource": {}},
                      {"schemaVersion": 1, "clearedAtBySource": {"outside": NOW.isoformat()}},
                      {"schemaVersion": 1, "clearedAtBySource": {"llbot": None}},
                      {"schemaVersion": 1, "clearedAtBySource": {"llbot": "2026-11-30T00:00:00"}},
                      {"schemaVersion": 1, "clearedAtBySource": {"llbot": (NOW + dt.timedelta(days=1)).isoformat()}}):
            with self.subTest(state=state):
                self.api.reports[commit]["weeklySourceNotification"] = state
                with self.assertRaises(weekly.EvidenceError):
                    self.notify(commit)
                self.assertFalse(self.api.items)


class WeeklyArchiveTests(cleanup_tests.GitFixture):
    def notify_reports(self, values):
        issues = IssueApi()
        original_request = self.api.request
        def request(method, path, body=None, **kwargs):
            if path.startswith("/issues"):
                return issues.request(method, path, body, **kwargs)
            return original_request(method, path, body, **kwargs)
        self.api.request = request
        for value in values:
            commit = workflow.publish_report(self.api, self.policy, {
                "schemaVersion": 1, "lastAttempt": {"status": "ok"}, "weekly": value})
            with patch.object(workflow, "policy_at", return_value={**self.policy, "enabled": True}), \
                    patch.object(workflow, "GitHub", return_value=self.api):
                workflow.notify_weekly(self.repo, commit)
                workflow.notify_weekly(self.repo, commit)
        return issues

    def test_quiet_observation_then_recurrence_is_not_hidden_by_the_old_notice(self):
        first = report()
        quiet_baseline = report(EvidenceClient(changed=False))
        quiet = report(EvidenceClient(changed=False), previous=quiet_baseline, at=NOW + dt.timedelta(days=7))
        issues = self.notify_reports((first, quiet, next_week(first, 14)))
        self.assertEqual(sum(method == "POST" for method, _, _ in issues.calls), 2)
        self.assertEqual(len(issues.items), 2)

    def test_same_week_quiet_then_recurrence_updates_once_and_retry_is_idempotent(self):
        first = report()
        quiet_baseline = report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))
        quiet = report(EvidenceClient(changed=False), previous=quiet_baseline, at=NOW + dt.timedelta(days=1))
        self.assertFalse(quiet["potentialImpact"])
        issues = self.notify_reports((first, quiet, next_week(first, 2)))
        self.assertEqual(sum(method == "POST" for method, _, _ in issues.calls), 1)
        self.assertEqual(sum(method == "PATCH" for method, _, _ in issues.calls), 1)
        self.assertEqual(len(issues.items), 1)

    def test_notification_rejects_stale_or_unverified_previous_observations_before_issue_writes(self):
        first = report()
        before = workflow.publish_report(self.api, self.policy, {
            "schemaVersion": 1, "lastAttempt": {"status": "ok"}, "weekly": first})
        later = next_week(first)
        current = workflow.publish_report(self.api, self.policy, {
            "schemaVersion": 1, "lastAttempt": {"status": "ok"}, "weekly": later})
        original_request = self.api.request
        for mutation in ("stale", "parents", "parent-identity", "parent-content", "parent-unavailable", "parent-future", "drift"):
            issues = IssueApi()
            notes_reads = 0
            def request(method, path, body=None, **kwargs):
                nonlocal notes_reads
                if path.startswith("/issues"):
                    return issues.request(method, path, body, **kwargs)
                if mutation == "parent-unavailable" and path == "/contents/" + workflow.STATUS_PATH + "?ref=" + before:
                    raise workflow.WorkflowError("Previous observation unavailable.")
                value = original_request(method, path, body, **kwargs)
                if path == "/git/ref/notes/qpet-upstream-status":
                    notes_reads += 1
                    if mutation == "drift" and notes_reads > 1:
                        value["object"]["sha"] = before
                if mutation == "parents" and path == "/git/commits/" + current:
                    value["parents"] *= 2
                if mutation == "parent-identity" and path == "/git/commits/" + before:
                    value["sha"] = "d" * 40
                if path == "/contents/" + workflow.STATUS_PATH + "?ref=" + before:
                    if mutation in {"parent-content", "parent-future"}:
                        changed = copy.deepcopy(first) if mutation == "parent-content" else next_week(later)
                        if mutation == "parent-content":
                            changed["sources"][0]["repository"] = "outside/untrusted"
                        value["content"] = base64.b64encode(json.dumps({"schemaVersion": 1,
                            "lastAttempt": {"status": "ok"}, "weekly": changed}).encode()).decode()
                return value
            with self.subTest(mutation=mutation), \
                    patch.object(self.api, "request", side_effect=request), \
                    patch.object(workflow, "policy_at", return_value={**self.policy, "enabled": True}), \
                    patch.object(workflow, "GitHub", return_value=self.api), \
                    self.assertRaises((workflow.WorkflowError, weekly.EvidenceError)):
                workflow.notify_weekly(self.repo, before if mutation == "stale" else current)
            self.assertFalse(any(method in {"POST", "PATCH"} for method, _, _ in issues.calls))

    def test_recovery_boundary_survives_real_notes_publication_and_report_recollection(self):
        warm = report(EvidenceClient(changed=False), at=NOW - dt.timedelta(days=7))
        clear = report(EvidenceClient(changed=False), previous=warm)
        self.assertFalse(clear["potentialImpact"])
        state = weekly.advance_notification_state(clear, {"weekly": warm})
        source_state = weekly.advance_source_notification_state(clear, {"weekly": warm})
        outer = {"schemaVersion": 1, "lastAttempt": {"status": "ok"}, "weekly": clear,
                 "weeklyNotification": state, "weeklySourceNotification": source_state}
        first = workflow.publish_report(self.api, self.policy, outer)
        restored = workflow.report_at(self.api, self.policy)
        self.assertEqual(restored["weeklyNotification"], state)
        self.assertEqual(restored["weeklySourceNotification"], source_state)
        self.assertEqual(set(restored["weeklyNotification"]), {"schemaVersion", "lastClearAt"})
        current = report(previous=clear, at=NOW + dt.timedelta(days=7))
        restored.update(weeklyNotification=weekly.advance_notification_state(current, restored),
                        weeklySourceNotification=weekly.advance_source_notification_state(current, restored), weekly=current)
        second = workflow.publish_report(self.api, self.policy, restored)
        reread = workflow.report_at(self.api, self.policy)
        self.assertEqual(reread["weeklyNotification"], state)
        self.assertEqual(reread["weeklySourceNotification"], source_state)
        self.assertEqual(self.command("show", "-s", "--format=%P", second, root=self.remote), first)
        self.assertEqual(self.command("show", second + ":" + weekly.report_path(clear["week"]), root=self.remote),
                         weekly.render(clear).strip())

    def test_historical_v1_and_current_v2_publish_and_preserve_the_previous_archive(self):
        historical = json.loads((Path(__file__).parent / "fixtures/weekly/rules-v1-extended.json").read_text("utf-8"))
        prior = workflow.publish_report(self.api, self.policy, {
            "schemaVersion": 1, "lastAttempt": {"status": "ok"}, "weekly": historical})
        path = weekly.report_path(historical["week"])
        original = subprocess.run(["git", "cat-file", "blob", prior + ":" + path], cwd=self.remote,
                                  capture_output=True, check=True).stdout
        current = report(previous=historical, at=NOW + dt.timedelta(days=7))
        commit = workflow.publish_report(self.api, self.policy, {
            "schemaVersion": 1, "lastAttempt": {"status": "ok"}, "weekly": current})
        archived = subprocess.run(["git", "cat-file", "blob", commit + ":" + path], cwd=self.remote,
                                  capture_output=True, check=True).stdout
        self.assertEqual(archived, original)
        restored = workflow.decode_report(self.request("GET", "/contents/" + workflow.STATUS_PATH + "?ref=" + commit))
        self.assertEqual(restored["weekly"], current)
        self.assertEqual(restored["weekly"]["rulesVersion"], 2)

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

    def test_rendered_external_markdown_stays_literal_and_roundtrips_through_history(self):
        class LinkedEvidence(EvidenceClient):
            def get(self, repository, suffix):
                value = super().get(repository, suffix)
                if unquote(urlsplit(suffix).path) == "/releases":
                    for item in value:
                        item["body"] = ("Read [deployment docs](https://docs.astrbot.app/deploy/). "
                                        "![image](https://images.example.invalid/pic.png) "
                                        r"A literal slash \\[guide](https://docs.example.invalid/).")
                return value
        value = report(LinkedEvidence())
        rendered = weekly.render(value)
        weekly._history_text(rendered, value["week"])
        outer = {"schemaVersion": 1, "lastAttempt": {"status": "ok"}, "weekly": value}
        first = workflow.publish_report(self.api, self.policy, outer)
        second = workflow.publish_report(self.api, self.policy, {"schemaVersion": 1, "lastAttempt": {"status": "failed"}})
        self.assertEqual(self.command("show", second + ":" + weekly.report_path(value["week"]), root=self.remote), rendered.strip())
        self.assertEqual(self.command("show", "-s", "--format=%P", second, root=self.remote), first)
        marker = f"<!-- qpet-upstream-weekly:v1 week={value['week']} -->\n"
        for link in ("[active](https://outside.invalid/)", r"[active\\](https://outside.invalid/)"):
            with self.subTest(link=link), self.assertRaises(weekly.EvidenceError):
                weekly._history_text(marker + link, value["week"])

    def test_blob_api_preserves_utf8_and_all_newlines(self):
        for content in ("中文报告\n\n", "中文报告\r\n\r\n", "中文报告 without final newline"):
            with self.subTest(newlines=repr(content[-4:])):
                payload = content.encode("utf-8")
                expected = hashlib.sha1(b"blob " + str(len(payload)).encode("ascii") + b"\0" + payload).hexdigest()
                identity = self.request("POST", "/git/blobs", {"content": content})["sha"]
                self.assertEqual(identity, expected)
                actual = self.request("GET", "/git/blobs/" + identity)
                self.assertEqual(base64.b64decode(actual["content"]), payload)

    def test_legacy_markdown_keeps_original_bytes_and_utc_week(self):
        value = report()
        week = value["week"]
        legacy = (f"# Q-PET 上游周报 {week}\n\n检查时间（UTC）：2026-11-30T03:17:00Z\n\n" +
                  "\n".join("## " + item["id"] + "\n\n风险：**low**\n" for item in weekly.SOURCES if item["kind"] == "component"))
        blob = self.request("POST", "/git/blobs", {"content": legacy})
        tree = self.create_tree([{ "path": weekly.report_path(week), "mode": "100644", "sha": blob["sha"]}],
                                self.command("rev-parse", self.main + "^{tree}", root=self.remote))
        previous = self.create_commit(tree, [])["sha"]
        self.command("update-ref", workflow.STATUS_REF, previous, root=self.remote)
        current = workflow.publish_report(self.api, self.policy, {"schemaVersion": 1, "lastAttempt": {"status": "failed"}})
        self.assertEqual(self.command("show", current + ":" + weekly.report_path(week), root=self.remote), legacy.strip())
        for invalid in (legacy.replace("2026-11-30T03:17:00Z", "2026-12-07T03:17:00Z"),
                        legacy + "<script>untrusted</script>\n", legacy + "[unsafe](https://outside.invalid/path)\n"):
            with self.subTest(invalid=invalid[-60:]), self.assertRaises(weekly.EvidenceError):
                weekly._history_text(invalid, week)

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
        notify.assert_called_once_with(self.api, value, commit, previous=None, notification_state=None, source_notification_state=None)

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
            content = subprocess.run(["git", "-C", str(self.remote), "cat-file", "blob", path.removeprefix("/git/blobs/")],
                                     capture_output=True, check=True).stdout
            return {"encoding": "base64", "content": base64.b64encode(content).decode("ascii")}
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
