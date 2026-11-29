import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

MODULE_PATH = Path(__file__).resolve().parents[1] / "source_build.py"
SPEC = importlib.util.spec_from_file_location("qpet_source_build", MODULE_PATH)
source_build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(source_build)


class SourceBuildTests(unittest.TestCase):
    def test_source_change_changes_fingerprint_but_runtime_dependencies_do_not(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            file = root / "main.py"
            file.write_text("first\n", "utf-8")
            before = source_build.fingerprint(root)
            (root / "node_modules").mkdir()
            (root / "node_modules" / "token.txt").write_text("private runtime data", "utf-8")
            self.assertEqual(before, source_build.fingerprint(root))
            file.write_text("second\n", "utf-8")
            self.assertNotEqual(before["sha256"], source_build.fingerprint(root)["sha256"])

    def test_artifact_hashes_reject_changed_or_missing_runtime(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            artifacts = root / "artifacts"
            artifacts.mkdir()
            script = artifacts / "llbot.js"
            script.write_text("built locally", "utf-8")
            manifest = root / "hashes.json"
            source_build.artifact_manifest(artifacts, manifest)
            source_build.verify_artifacts(artifacts, manifest)
            script.write_text("tampered", "utf-8")
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                source_build.verify_artifacts(artifacts, manifest)
            script.unlink()
            with self.assertRaisesRegex(ValueError, "Missing"):
                source_build.verify_artifacts(artifacts, manifest)

    def test_artifact_manifest_cannot_escape_build_tree(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest = root / "hashes.json"
            manifest.write_text(json.dumps({"../private.txt": "0" * 64}), "utf-8")
            with self.assertRaisesRegex(ValueError, "unsafe"):
                source_build.verify_artifacts(root, manifest)

    def test_astrbot_wheel_requires_the_locally_built_dashboard(self):
        with tempfile.TemporaryDirectory() as temporary:
            wheel = Path(temporary) / "astrbot.whl"
            with zipfile.ZipFile(wheel, "w") as archive:
                archive.writestr("astrbot/__init__.py", "")
            with self.assertRaisesRegex(ValueError, "locally built dashboard"):
                source_build.verify_wheel(wheel, "astrbot")
            with zipfile.ZipFile(wheel, "a") as archive:
                archive.writestr("astrbot/dashboard/dist/index.html", "local frontend")
            source_build.verify_wheel(wheel, "astrbot")

    def test_maibot_dashboard_package_includes_frontend_and_license(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "maibot"
            dist = source / "dashboard/dist"
            dist.mkdir(parents=True)
            (dist / "index.html").write_text("built from source", "utf-8")
            (source / "dashboard/package.json").write_text('{"version":"1.10.8"}', "utf-8")
            (source / "LICENSE").write_text("upstream license", "utf-8")
            package = root / "package"
            source_build.dashboard_package(source, package)
            self.assertEqual((package / "maibot_dashboard/dist/index.html").read_text(), "built from source")
            self.assertEqual((package / "LICENSE").read_text(), "upstream license")
            self.assertIn('version = "1.10.8"', (package / "pyproject.toml").read_text())

    def test_sources_cannot_read_through_external_symlink(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            source.mkdir()
            private = root / "private.txt"
            private.write_text("not source", "utf-8")
            try:
                (source / "leak.txt").symlink_to(private)
            except OSError:
                self.skipTest("Symlink creation is unavailable on this Windows runner")
            with self.assertRaisesRegex(ValueError, "escapes"):
                source_build.fingerprint(source)


if __name__ == "__main__":
    unittest.main()
