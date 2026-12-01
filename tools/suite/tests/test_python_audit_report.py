"""Regression scenarios for stale evidence and exact CI/attestation attribution."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import python_audit_report as report


class AuditReportEvidenceTests(unittest.TestCase):
    HEAD = "a" * 40
    TREE = "b" * 40
    WORKFLOW = "c" * 40

    @classmethod
    def setUpClass(cls):
        cls.proof = report.dependencies.plan(report.REPO)
        cls.matrix = report.dependencies.matrix(report.REPO)
        cls.plan = {"buildId": "reviewed-build", "sources": {
            component: {"directory": f"vendor/{component}", "sha256": str(index) * 64}
            for index, component in enumerate(("astrbot", "maibot"), 1)}}
        cls.harness = hashlib.sha256((report.REPO / "tools/suite/python_build_audit.py").read_bytes()).hexdigest()

    def generate(self, evidence=None, ci=None, *, dirty=False):
        def git(*args):
            if args == ("rev-parse", "HEAD"):
                return self.HEAD
            if args == ("rev-parse", "HEAD^{tree}"):
                return self.TREE
            if args == ("rev-parse", "HEAD:" + report.SUITE_WORKFLOW):
                return self.WORKFLOW
            if args == ("status", "--porcelain"):
                return "?? untracked-source.py" if dirty else ""
            raise AssertionError(args)
        with patch.object(report, "git", side_effect=git), patch.object(report.dependencies, "plan", return_value=self.proof), \
             patch.object(report.dependencies, "matrix", return_value=self.matrix), patch.object(report.source_build, "plan", return_value=self.plan):
            return report.make_report(evidence or {}, ci or {})

    def evidence(self):
        return {"sourceBuildId": self.plan["buildId"], "harnessSha256": self.harness,
                "dependencyFingerprint": self.proof["fingerprint"], "result": "passed", "platform": "linux",
                "scope": "Python packaging fixture only", "sourceCommit": self.HEAD, "sourceDirty": False,
                "steps": [{"name": "build", "result": "passed", "exitCode": 0, "command": ["uv", "build"]}]}

    def ci_run(self, path, identity, attempt=1, *, conclusion="success", status="completed", name=None):
        return {"id": identity, "attempt": attempt, "workflowPath": path, "headSha": self.HEAD,
                "status": status, "conclusion": conclusion, "name": name or path,
                "url": f"{report.URL}/actions/runs/{identity}"}

    def ci(self, *, attest=True):
        data = {"runs": [self.ci_run(report.AUDIT_WORKFLOW, 100), self.ci_run(report.SUITE_WORKFLOW, 200)]}
        if attest:
            data["attestation"] = {
                "status": {"context": "qpet/upstream-integration", "state": "success", "creator": {"login": "github-actions[bot]"},
                           "target_url": f"{report.URL}/actions/runs/300/job/400"},
                "proof": {"state": "success", "source_head": self.HEAD, "source_tree": self.TREE,
                          "source_run": 200, "source_attempt": 1, "workflow_blob": self.WORKFLOW},
                "controller": {**self.ci_run(report.ATTEST_WORKFLOW, 300), "repository": report.REPOSITORY}}
        return data

    def status(self, value, task_id="OPS-PY-008"):
        return next(task["status"] for task in value["tasks"] if task["id"] == task_id)

    def test_no_execution_evidence_is_unknown(self):
        value = self.generate()
        self.assertEqual(self.status(value), "无法确认")
        self.assertEqual(self.status(value, "OPS-PY-004"), "无法确认")
        self.assertEqual(value["tests"][0]["status"], "无法确认")

    def test_each_changed_binding_makes_native_evidence_stale(self):
        for field in ("sourceBuildId", "harnessSha256", "dependencyFingerprint"):
            evidence = self.evidence()
            evidence[field] = "different"
            with self.subTest(field=field):
                value = self.generate(evidence)
                self.assertFalse(value["meta"]["evidenceFresh"])
                self.assertEqual(self.status(value, "OPS-PY-004"), "过期")

    def test_explicit_blocked_result_is_blocked(self):
        evidence = self.evidence()
        evidence["result"] = "blocked"
        self.assertEqual(self.status(self.generate(evidence)), "阻塞")

    def test_failed_historical_evidence_expires_after_input_changes(self):
        evidence = self.evidence()
        evidence.update(result="failed", sourceBuildId="old-inputs")
        value = self.generate(evidence)
        self.assertEqual(self.status(value), "过期")

    def test_failed_job_blocks_active_suite_without_discrediting_completed_packaging(self):
        ci = self.ci(attest=False)
        ci["runs"][1].update(status="in_progress", conclusion=None, jobs=[
            {"id": 201, "name": "Windows lifecycle", "status": "completed", "conclusion": "failure"},
            {"id": 202, "name": "Windows full installation", "status": "in_progress", "conclusion": None}])
        value = self.generate(ci=ci)
        self.assertEqual(self.status(value), "阻塞")
        self.assertEqual(self.status(value, "OPS-PY-004"), "已验证")
        failed = next(row for row in value["tests"] if row["name"] == "Windows lifecycle")
        self.assertEqual(failed["status"], "阻塞")
        pending = next(row for row in value["tests"] if row["name"] == "Windows full installation")
        self.assertEqual(pending["status"], "无法确认")

    def test_inconsistent_success_and_failed_job_never_passes(self):
        ci = self.ci()
        ci["runs"][0]["jobs"] = [{"id": 101, "status": "completed", "conclusion": "failure"}]
        self.assertEqual(self.status(self.generate(ci=ci), "OPS-PY-004"), "阻塞")

    def test_new_pending_run_supersedes_old_success(self):
        ci = self.ci()
        ci["runs"].append(self.ci_run(report.AUDIT_WORKFLOW, 101, conclusion=None, status="in_progress"))
        value = self.generate(ci=ci)
        self.assertNotEqual(self.status(value), "已验证")
        self.assertEqual(value["meta"]["selectedRuns"][report.AUDIT_WORKFLOW]["id"], 101)
        old = next(row for row in value["tests"] if row["command"] == "run 100 / attempt 1")
        self.assertEqual(old["status"], "过期")

    def test_successful_retry_supersedes_old_failure(self):
        ci = self.ci()
        ci["runs"] += [self.ci_run(report.AUDIT_WORKFLOW, 100, 1, conclusion="failure"),
                       self.ci_run(report.AUDIT_WORKFLOW, 100, 2)]
        self.assertEqual(self.status(self.generate(ci=ci)), "已验证")

    def test_workflow_display_name_does_not_establish_identity(self):
        ci = {"runs": [self.ci_run(".github/workflows/unrelated.yml", 900,
                                      name="Python dependency and reproducibility audit")]}
        self.assertNotEqual(self.status(self.generate(ci=ci), "OPS-PY-004"), "已验证")

    def test_full_acceptance_requires_independent_proof(self):
        value = self.generate(ci=self.ci(attest=False))
        self.assertEqual(self.status(value), "部分验证")
        self.assertFalse(value["meta"]["attestationVerified"])

    def test_valid_bot_controller_proof_does_not_require_missing_status_app_id(self):
        value = self.generate(ci=self.ci())
        self.assertEqual(self.status(value), "已验证")
        self.assertTrue(value["meta"]["attestationVerified"])

    def test_wrong_actor_controller_or_source_attempt_never_attests(self):
        mutations = (("status", "creator", "unrelated-user"), ("controller", "workflowPath", ".github/workflows/fake.yml"),
                     ("proof", "source_attempt", 2), ("proof", "source_tree", "d" * 40),
                     ("proof", "workflow_blob", "e" * 40))
        for section, field, value in mutations:
            ci = self.ci()
            ci["attestation"][section][field] = value
            with self.subTest(field=field):
                result = self.generate(ci=ci)
                self.assertFalse(result["meta"]["attestationVerified"])
                self.assertNotEqual(self.status(result), "已验证")

    def test_suite_retry_requires_matching_new_attestation(self):
        ci = self.ci()
        ci["runs"].append(self.ci_run(report.SUITE_WORKFLOW, 200, 2))
        self.assertFalse(self.generate(ci=ci)["meta"]["attestationVerified"])

    def test_dirty_tree_hashes_are_not_attributed_to_head_blobs(self):
        value = self.generate(self.evidence(), self.ci(), dirty=True)
        self.assertTrue(value["meta"]["sourceDirty"])
        self.assertTrue(all(row["sourceCommit"] is None for row in value["hashes"]))
        links = [item for task in value["tasks"] for item in task["evidence"] if item.get("path")]
        self.assertTrue(all("url" not in item and item["sourceDirty"] for item in links))
        self.assertNotEqual(self.status(value), "已验证")

    def test_matrix_sources_are_actual_files_not_pattern_paths(self):
        value = self.generate()
        for rows in value["matrices"].values():
            for row in rows:
                self.assertIsInstance(row["source"], list)
                self.assertTrue(all((report.REPO / path).is_file() for path in row["source"]))

    def test_private_plugin_compatibility_stays_partial_after_ci(self):
        value = self.generate(ci=self.ci())
        self.assertEqual(self.status(value, "OPS-PY-010"), "部分验证")
        item = next(task for task in value["tasks"] if task["id"] == "OPS-PY-010")
        self.assertIn("尚未执行", item["actualResult"])

    def test_markdown_contains_complete_data_sections(self):
        text = report.markdown(self.generate())
        for heading in ("三类完整依赖矩阵", "### AstrBot", "### MaiBot", "### Dashboard",
                        "构建后端与缓存身份检查清单", "实际测试与未执行状态", "上游更新影响", "可复制执行命令"):
            self.assertIn(heading, text)
        self.assertIn("未执行或未提供结果", text)

    def test_cli_exports_self_contained_json_and_markdown(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = subprocess.run([sys.executable, "-B", str(report.REPO / "tools/suite/python_audit_report.py"),
                "--output", str(root / "report.json"), "--markdown", str(root / "report.md")],
                cwd=report.REPO, text=True, capture_output=True, check=True)
            value = json.loads((root / "report.json").read_text())
            self.assertEqual(len(value["tasks"]), 11)
            self.assertIn("三类完整依赖矩阵", (root / "report.md").read_text())
            self.assertIn("evidenceFresh", result.stdout)


if __name__ == "__main__":
    unittest.main()
