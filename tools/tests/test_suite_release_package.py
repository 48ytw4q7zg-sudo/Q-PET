"""Release corruption checks and real PowerShell packaging of an isolated fixture."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import warnings
import zipfile

REPOSITORY = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("release_package", REPOSITORY / "tools/suite/release_package.py")
PACKAGE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PACKAGE)
COMMIT = "a" * 40
VERSION = "q-pet-suite-fixture"
POWERSHELL = shutil.which("powershell") or shutil.which("pwsh")


def fixture_files() -> dict[str, bytes]:
    files = {name: b"source fixture\n" for name in PACKAGE.REQUIRED}
    files.update({f"vendor/{vendor}/source.txt": b"vendored source\n" for vendor in PACKAGE.VENDORS})
    files["SHA256SUMS.txt"] = "".join(
        f"{hashlib.sha256(content).hexdigest()}  {name}\n" for name, content in sorted(files.items())
    ).encode()
    files["RELEASE-GIT-INDEX.json"] = json.dumps({"schemaVersion": 1, "commit": COMMIT, "files": {
        name: {"mode": "100644", "blob": hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()}
        for name, content in files.items()}}).encode()
    files["RELEASE-MANIFEST.json"] = json.dumps({
        "commit": COMMIT, "version": VERSION, "sourceMode": "Vendor", "target": "Windows x64",
    }).encode()
    files["START-HERE.txt"] = b"Extract and run Install-QPetSuite.cmd\n"
    return files


class PackageIntegrityTests(unittest.TestCase):
    def verify(self, files, *, extra=None):
        with tempfile.TemporaryDirectory() as temporary:
            archive = Path(temporary) / "suite.zip"
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as package:
                for name, content in files.items():
                    package.writestr(PACKAGE.PREFIX + name, content)
                if extra:
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore", UserWarning)
                        package.writestr(*extra)
            return PACKAGE.verify(archive, COMMIT, VERSION)

    def test_archive_entry_count_limit_is_enforced_before_verification(self):
        files = fixture_files()
        with unittest.mock.patch.object(PACKAGE, "MAX_ARCHIVE_ENTRIES", len(files) - 1):
            with self.assertRaisesRegex(ValueError, "too many entries"):
                self.verify(files)

    def test_total_uncompressed_size_limit_is_enforced(self):
        files = fixture_files()
        files["README-large.txt"] = b"x" * 100
        with unittest.mock.patch.object(PACKAGE, "MAX_TOTAL_UNCOMPRESSED_BYTES", 50):
            with self.assertRaisesRegex(ValueError, "total uncompressed-size limit"):
                self.verify(files)

    def test_single_entry_uncompressed_size_limit_is_enforced(self):
        files = fixture_files()
        files["README-large.txt"] = b"x" * 100
        with unittest.mock.patch.object(PACKAGE, "MAX_ENTRY_UNCOMPRESSED_BYTES", 50):
            with self.assertRaisesRegex(ValueError, "entry exceeds the uncompressed-size limit"):
                self.verify(files)

    def test_extreme_compression_ratio_is_rejected(self):
        files = fixture_files()
        files["vendor/astrbot/source.txt"] = b"0" * (2 * 1024 * 1024)
        with unittest.mock.patch.object(PACKAGE, "MAX_ENTRY_COMPRESSION_RATIO", 2):
            with self.assertRaisesRegex(ValueError, "compression-ratio limit"):
                self.verify(files)

    def test_complete_source_installer_verifies_without_git(self):
        files = fixture_files()
        self.assertEqual(self.verify(files), len(files) - 4)

    def test_corrupted_source_rejected(self):
        files = fixture_files()
        files["Install-QPetSuite.cmd"] += b"changed"
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            self.verify(files)

    def test_omitted_vendored_file_rejected(self):
        files = fixture_files()
        del files["vendor/astrbot/source.txt"]
        with self.assertRaisesRegex(ValueError, "Missing vendored source"):
            self.verify(files)

    def test_added_runtime_or_unlisted_file_rejected(self):
        for name in (".runtime/credentials.json", ".git/config", "extra.txt"):
            with self.subTest(name=name):
                files = fixture_files()
                files[name] = b"must not ship"
                with self.assertRaises(ValueError):
                    self.verify(files)

    def test_duplicate_case_collision_and_escaping_entries_rejected(self):
        for name in ("Q-PET-Suite/Install-QPetSuite.cmd", "Q-PET-Suite/install-qpetsuite.cmd",
                     "Q-PET-Suite/../outside", "outside", "Q-PET-Suite/C:/outside"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.verify(fixture_files(), extra=(name, b"unexpected"))

    def test_wrong_commit_or_version_rejected(self):
        for key, value in (("commit", "b" * 40), ("version", "old-release"), ("sourceMode", "Release")):
            with self.subTest(key=key):
                files = fixture_files()
                manifest = json.loads(files["RELEASE-MANIFEST.json"])
                manifest[key] = value
                files["RELEASE-MANIFEST.json"] = json.dumps(manifest).encode()
                with self.assertRaisesRegex(ValueError, "selected commit/version"):
                    self.verify(files)

    def test_mode_index_must_bind_all_packaged_blobs_to_the_commit(self):
        for change in ("blob", "mode", "commit", "missing"):
            files = fixture_files()
            index = json.loads(files["RELEASE-GIT-INDEX.json"])
            if change == "commit":
                index["commit"] = "b" * 40
            elif change == "missing":
                del index["files"]["Install-QPetSuite.cmd"]
            else:
                index["files"]["Install-QPetSuite.cmd"][change] = "b" * 40 if change == "blob" else "160000"
            files["RELEASE-GIT-INDEX.json"] = json.dumps(index).encode()
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "Git index"):
                self.verify(files)

    def test_mode_index_rejects_escaping_and_traversed_source_links(self):
        for target, nested in ((b"../../../outside", False), (b"/outside", False),
                               (b"../../tools/Install-QPetSuite.ps1", True)):
            files = fixture_files()
            name = "vendor/astrbot/source.txt"
            files[name] = target
            if nested:
                files[name + "/child"] = b"unsafe nested entry"
            public = {key: value for key, value in files.items() if key not in PACKAGE.GENERATED and key != "SHA256SUMS.txt"}
            files["SHA256SUMS.txt"] = "".join(hashlib.sha256(content).hexdigest() + "  " + key + "\n" for key, content in sorted(public.items())).encode()
            public["SHA256SUMS.txt"] = files["SHA256SUMS.txt"]
            files["RELEASE-GIT-INDEX.json"] = json.dumps({"schemaVersion": 1, "commit": COMMIT, "files": {
                key: {"mode": "120000" if key == name else "100644", "blob": hashlib.sha1(b"blob " + str(len(value)).encode() + b"\0" + value).hexdigest()}
                for key, value in public.items()}}).encode()
            with self.subTest(target=target, nested=nested), self.assertRaisesRegex(ValueError, "link"):
                self.verify(files)


@unittest.skipUnless(POWERSHELL and shutil.which("git"), "Requires PowerShell and Git")
class PackageScriptTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.parent = Path(self.temporary.name)
        self.root = self.parent / "repository"
        self.root.mkdir()
        for name, content in fixture_files().items():
            if name in PACKAGE.GENERATED or name == "SHA256SUMS.txt":
                continue
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        for name in (".gitattributes", "tools/New-QPetReleasePackage.ps1", "tools/file-checksums.py", "tools/suite/release_package.py"):
            shutil.copyfile(REPOSITORY / name, self.root / name)
        (self.root / ".gitignore").write_text(".runtime/\n")
        self.git("init", "--quiet")
        # Exercise the Windows Git default with the same byte-preserving
        # attributes as the actual release repository.
        self.git("config", "core.autocrlf", "true")
        self.git("add", ".")
        subprocess.run([sys.executable, str(self.root / "tools/file-checksums.py"), "--write"], check=True,
                       capture_output=True)
        self.git("add", "SHA256SUMS.txt")
        self.git("-c", "user.name=Q-PET test", "-c", "user.email=test@example.invalid", "commit", "--quiet", "-m", "Fixture")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args]).decode().strip()

    def package(self, output=None):
        return subprocess.run([
            POWERSHELL, "-NoProfile", "-NonInteractive", "-File", str(self.root / "tools/New-QPetReleasePackage.ps1"),
            "-Version", VERSION, "-OutputDirectory", str(output or self.parent / "artifacts"),
        ], capture_output=True, text=True, timeout=60)

    def test_package_records_the_exact_commit_and_excludes_ignored_runtime(self):
        (self.root / ".runtime").mkdir()
        (self.root / ".runtime/secret.json").write_text('{"fixture":"not for release"}')
        result = self.package()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        output = self.parent / "artifacts"
        archive, = output.glob("*.zip")
        manifest, = output.glob("*.manifest.json")
        metadata = json.loads(manifest.read_text("utf-8-sig"))
        self.assertEqual(metadata["commit"], self.git("rev-parse", "HEAD"))
        PACKAGE.verify(archive, metadata["commit"], VERSION)
        checksum, = output.glob("*.sha256")
        self.assertEqual(checksum.read_text().strip(), f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}")
        self.assertEqual(self.git("status", "--porcelain"), "")
        repeat = self.package()
        self.assertNotEqual(repeat.returncode, 0)
        self.assertIn("already exists", repeat.stdout + repeat.stderr)

    def test_dirty_source_and_repository_output_rejected(self):
        result = self.package(self.root)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("outside the repository", result.stdout + result.stderr)
        self.assertEqual(self.git("status", "--porcelain"), "")
        (self.root / "Install-QPetSuite.cmd").write_bytes(b"uncommitted change")
        result = self.package()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("clean working tree", result.stdout + result.stderr)
        self.assertFalse((self.parent / "artifacts").exists())

    def test_detached_ci_checkout_keeps_exact_commit_without_a_branch_name(self):
        commit = self.git("rev-parse", "HEAD")
        self.git("checkout", "--detach", "--quiet", commit)
        self.assertEqual(self.git("branch", "--show-current"), "")
        result = self.package()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        output = self.parent / "artifacts"
        manifest, = output.glob("*.manifest.json")
        metadata = json.loads(manifest.read_text("utf-8-sig"))
        self.assertEqual(metadata["commit"], commit)
        self.assertEqual(metadata["branch"], "")
        archive, = output.glob("*.zip")
        PACKAGE.verify(archive, commit, VERSION)


if __name__ == "__main__":
    unittest.main()
