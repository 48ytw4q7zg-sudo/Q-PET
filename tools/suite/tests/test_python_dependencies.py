"""Negative-first validation of reviewed Python dependency inputs."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import python_dependencies as locks
import python_build_audit as audit_harness

REPOSITORY = Path(__file__).resolve().parents[3]


class PythonDependencyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.repo = self.base / "repo"
        for relative in locks.INPUTS | locks.LOCKS | {locks.RECORD, "deploy/components.lock.json"}:
            target = self.repo / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPOSITORY / relative, target)

    def wheel(self, name, version, *, dashboard=False, dependencies=()):
        path = self.base / f"{name.replace('-', '_')}-{version}-py3-none-any.whl"
        metadata = f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
        metadata += "".join(f"Requires-Dist: {requirement}\n" for requirement in dependencies)
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(f"{name.replace('-', '_')}-{version}.dist-info/METADATA", metadata)
            if dashboard:
                archive.writestr("maibot_dashboard/dist/index.html", "<html>test fixture</html>")
        return path

    def receipt(self):
        return json.loads((self.repo / locks.RECORD).read_text())

    def write_receipt(self, receipt):
        (self.repo / locks.RECORD).write_text(json.dumps(receipt))

    def test_real_reviewed_locks_validate(self):
        proof = locks.plan(self.repo)
        self.assertEqual(proof["uvVersion"], "0.13.10")
        self.assertEqual(proof["backendVersions"]["hatchling"], "1.33.0")
        self.assertEqual(proof["backendVersions"]["setuptools"], "84.2.1")
        self.assertGreater(proof["packageCounts"]["astrbot"]["windows"], 100)

    def test_upstream_manifest_change_fails_before_install(self):
        with (self.repo / "vendor/astrbot/pyproject.toml").open("a") as stream:
            stream.write("\n# upstream changed\n")
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            locks.plan(self.repo)

    def test_runtime_lock_change_fails(self):
        path = self.repo / locks.RUNTIME_LOCKS["maibot"]["linux"]
        path.write_text(path.read_text().replace("silk-python==0.2.9", "silk-python==0.2.8"))
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            locks.plan(self.repo)

    def test_invalid_receipt_hash_fails(self):
        record = self.receipt()
        record["inputs"]["../escape"] = "0" * 64
        self.write_receipt(record)
        with self.assertRaisesRegex(ValueError, "file set differs"):
            locks.plan(self.repo)

    def test_duplicate_receipt_keys_fail(self):
        path = self.repo / locks.RECORD
        path.write_text(path.read_text().replace('"schemaVersion": 1', '"schemaVersion": 1, "schemaVersion": 1'))
        with self.assertRaisesRegex(ValueError, "Duplicate key"):
            locks.plan(self.repo)

    def test_python_patch_change_requires_review(self):
        path = self.repo / "deploy/components.lock.json"
        data = json.loads(path.read_text())
        data["components"]["astrbot"]["python"] = "3.12.17"
        path.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "interpreter/toolchain"):
            locks.plan(self.repo)

    def test_unrelated_component_change_does_not_relock_python(self):
        initial = locks.plan(self.repo)["fingerprint"]
        path = self.repo / "deploy/components.lock.json"
        data = json.loads(path.read_text())
        data["components"]["llbot"]["version"] = "0.0.0-test"
        path.write_text(json.dumps(data))
        self.assertEqual(initial, locks.plan(self.repo)["fingerprint"])

    def test_sdk_pin_change_requires_review(self):
        path = self.repo / "deploy/components.lock.json"
        data = json.loads(path.read_text())
        data["bootstrap"]["maiPluginSdk"]["requirement"] = "maibot-plugin-sdk==2.24.0"
        path.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "SDK/OneBot"):
            locks.plan(self.repo)

    def test_all_pins_require_hashes(self):
        for payload in (b"a==1.0\n", b"a>=1.0 --hash=sha256:" + b"0" * 64,
                        b"--index-url https://example.test\n", b"a @ https://example.test/a.whl\n"):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                locks.parse_lock(payload)

    def test_duplicate_pins_fail(self):
        entry = b"a==1.0 \\\n    --hash=sha256:" + b"0" * 64 + b"\n"
        with self.assertRaisesRegex(ValueError, "Duplicate package"):
            locks.parse_lock(entry + entry)

    def test_staged_manifest_change_fails(self):
        staged = self.base / "stage"
        shutil.copytree(self.repo / "vendor", staged)
        locks.verify_staged(self.repo, staged)
        (staged / "maibot/dashboard/package.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "Staged Python"):
            locks.verify_staged(self.repo, staged)

    def test_staging_cannot_be_vendor(self):
        with self.assertRaisesRegex(ValueError, "separate source"):
            locks.verify_staged(self.repo, self.repo / "vendor")

    def test_materialize_astrbot_binds_local_wheel_bytes(self):
        core = self.wheel("AstrBot", "4.29.4")
        output = self.base / "install.txt"
        result = locks.requirements(self.repo, "astrbot", output, platform="linux", wheel=core)
        self.assertIn(core.as_uri(), output.read_text())
        self.assertIn(locks.digest(core.read_bytes()), output.read_text())
        self.assertEqual(result["sha256"], locks.digest(output.read_bytes()))

    def test_materialize_maibot_replaces_registry_dashboard(self):
        core = self.wheel("MaiBot", "1.4.9")
        dashboard = self.wheel("maibot-dashboard", "1.10.9", dashboard=True)
        output = self.base / "install.txt"
        locks.requirements(self.repo, "maibot", output, platform="windows", wheel=core,
                           dashboard_wheel=dashboard)
        contents = output.read_text()
        self.assertNotIn("maibot-dashboard==", contents)
        self.assertIn("maibot-dashboard @ " + dashboard.as_uri(), contents)
        self.assertIn("silk-python==", contents)
        self.assertIn("maibot-plugin-sdk==2.23.0", contents)

    def test_missing_local_dashboard_rejected(self):
        with self.assertRaisesRegex(ValueError, "locally built Dashboard"):
            locks.requirements(self.repo, "maibot", self.base / "install.txt", platform="linux",
                               wheel=self.wheel("MaiBot", "1.4.9"))

    def test_wrong_wheel_metadata_rejected(self):
        with self.assertRaisesRegex(ValueError, "metadata does not match"):
            locks.requirements(self.repo, "astrbot", self.base / "install.txt", platform="linux",
                               wheel=self.wheel("MaiBot", "1.4.9"))

    def test_dashboard_runtime_dependency_change_fails(self):
        dashboard = self.wheel("maibot-dashboard", "1.10.9", dashboard=True, dependencies=("anything>=1",))
        with self.assertRaisesRegex(ValueError, "gained runtime dependencies"):
            locks.wheel_identity(dashboard, "maibot-dashboard", "1.10.9")

    def test_dashboard_without_dist_fails(self):
        with self.assertRaisesRegex(ValueError, "no built index"):
            locks.wheel_identity(self.wheel("maibot-dashboard", "1.10.9"), "maibot-dashboard", "1.10.9")

    def test_materialization_cannot_replace_a_lock(self):
        with self.assertRaisesRegex(ValueError, "overwrite source"):
            locks.requirements(self.repo, "astrbot", self.repo / locks.RUNTIME_LOCKS["astrbot"]["linux"],
                               platform="linux", wheel=self.wheel("AstrBot", "4.29.4"))

    def test_symlink_lock_is_rejected(self):
        path = self.repo / locks.BUILD_CONSTRAINTS
        original = self.base / "external-lock"
        shutil.copyfile(path, original)
        path.unlink()
        try:
            path.symlink_to(original)
        except OSError:
            self.skipTest("Host does not permit creating symbolic links")
        with self.assertRaisesRegex(ValueError, "link or reparse"):
            locks.plan(self.repo)

    def test_matrix_distinguishes_dashboard_runtime_and_backend(self):
        result = locks.matrix(self.repo)
        self.assertEqual(result["dashboard"]["direct"], [])
        self.assertEqual(result["dashboard"]["transitive"], [])
        self.assertIn("setuptools", result["dashboard"]["backend"]["build-backend"])


class NativeRejectionEvidenceTests(unittest.TestCase):
    """A failed download or stray wheel must never count as a hash-rejection pass."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.audit = object.__new__(audit_harness.Audit)
        self.audit.work = self.root / "work"
        self.audit.work.mkdir()
        self.audit.env = audit_harness.environment()
        self.audit.evidence = {"steps": []}
        self.audit.save = Mock()

    def command(self, text, exit_code=2):
        return [sys.executable, "-I", "-B", "-c", f"import sys; print({text!r}); sys.exit({exit_code})"]

    def test_network_failure_records_failed_step_before_raise(self):
        with patch.object(audit_harness, "REPOSITORY", self.root), self.assertRaisesRegex(RuntimeError, "required rejection"):
            self.audit.run("negative", self.command("Connection timed out"), expected_failure=True,
                           failure_contains="Hash mismatch")
        self.assertEqual(self.audit.evidence["steps"][-1]["result"], "failed")
        self.assertIn("required rejection", self.audit.evidence["steps"][-1]["reason"])
        self.audit.save.assert_called_once()

    def test_hash_rejection_with_wheel_records_failure(self):
        out = self.root / "out"
        out.mkdir()
        (out / "unexpected.whl").write_bytes(b"unexpected artifact")
        with patch.object(audit_harness, "REPOSITORY", self.root), self.assertRaisesRegex(RuntimeError, "produced a wheel"):
            self.audit.run("negative", self.command("Hash mismatch"), expected_failure=True,
                           failure_contains="Hash mismatch", forbidden_artifacts=out)
        self.assertEqual(self.audit.evidence["steps"][-1]["result"], "failed")
        self.audit.save.assert_called_once()

    def test_specific_hash_rejection_without_wheel_records_pass(self):
        with patch.object(audit_harness, "REPOSITORY", self.root):
            self.audit.run("negative", self.command("Hash mismatch"), expected_failure=True,
                           failure_contains="Hash mismatch", forbidden_artifacts=self.root / "missing-output")
        self.assertEqual(self.audit.evidence["steps"][-1]["result"], "passed")
        self.assertIn("produced no wheel", self.audit.evidence["steps"][-1]["reason"])

    def test_zero_exit_does_not_pass_negative_gate(self):
        with patch.object(audit_harness, "REPOSITORY", self.root), self.assertRaisesRegex(RuntimeError, "command succeeded"):
            self.audit.run("negative", self.command("Hash mismatch", 0), expected_failure=True,
                           failure_contains="Hash mismatch")
        self.assertEqual(self.audit.evidence["steps"][-1]["result"], "failed")

    def test_timeout_does_not_pass_negative_gate(self):
        accepted, reason = audit_harness.classify_step(None, "Hash mismatch", expected_failure=True,
                                                       failure_contains="Hash mismatch")
        self.assertFalse(accepted)
        self.assertIn("timeout", reason)

    def test_unspecified_failure_semantics_never_pass(self):
        accepted, reason = audit_harness.classify_step(2, "Any nonzero exit", expected_failure=True)
        self.assertFalse(accepted)
        self.assertIn("criterion", reason)

    def test_copyable_uv_name_resolves_through_path(self):
        with patch.object(audit_harness.shutil, "which", return_value=sys.executable) as lookup:
            self.assertEqual(audit_harness.resolve_uv(Path("uv")), Path(sys.executable).absolute())
        lookup.assert_called_once_with("uv")


if __name__ == "__main__":
    unittest.main()
