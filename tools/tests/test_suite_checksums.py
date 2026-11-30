"""Release ZIP and Windows/Linux symlink checksum regression checks."""
from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "file-checksums.py"
SPEC = importlib.util.spec_from_file_location("qpet_checksums", SOURCE)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class ChecksumTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("git"), "Requires Git checkout conversion")
    def test_vendor_attributes_preserve_release_bytes_on_windows_and_linux_checkout(self):
        repository = SOURCE.parents[1]
        attribute_paths = (".gitattributes", "vendor/llbot-core/.gitattributes", "vendor/llbot-ntqq/.gitattributes",
                           "vendor/maibot/.gitattributes", "vendor/maibot/src/A_memorix/.gitattributes")
        files = {
            "vendor/llbot-core/docker/build.bat": b"@echo off\necho fixture\n",
            "vendor/llbot-core/docker/test-build-amd64.ps1": b"Write-Output 'fixture'\n",
            "vendor/llbot-core/script/npm-publish-dist.bat": b"@echo off\necho fixture\n",
            "vendor/maibot/pet-clients/android/gradlew.bat": b"@echo off\necho fixture\n",
            "vendor/maibot/pet-clients/desktop/start.cmd": b"@echo off\necho fixture\n",
            "vendor/maibot/src/A_memorix/fixture.py": b"first_line = 1\nsecond_line = 2\n",
            "vendor/maibot/src/A_memorix/original-crlf.txt": b"original\r\nsource\r\n",
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in attribute_paths:
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(repository / name, target)
            for name, payload in files.items():
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(payload)
            subprocess.run(["git", "init", "--quiet", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "-c", "core.autocrlf=false", "add", "."], check=True)
            for autocrlf in ("false", "true"):
                for name in files:
                    (root / name).unlink()
                subprocess.run(["git", "-C", str(root), "-c", "core.autocrlf=" + autocrlf,
                                "checkout", "--", *files], check=True)
                for name, payload in files.items():
                    with self.subTest(autocrlf=autocrlf, path=name):
                        self.assertEqual((root / name).read_bytes(), payload)
                        self.assertEqual(MODULE.digest(root / name), hashlib.sha256(payload).hexdigest())

    def test_symlink_and_windows_placeholder_have_the_same_digest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "AGENTS.md").write_text("not the link contents\n", encoding="utf-8")
            placeholder = root / "placeholder"
            placeholder.write_bytes(b"AGENTS.md")
            expected = hashlib.sha256(b"AGENTS.md").hexdigest()
            self.assertEqual(MODULE.digest(placeholder), expected)
            try:
                (root / "CLAUDE.md").symlink_to("AGENTS.md")
            except OSError:
                return  # Windows without CreateSymbolicLink privilege still tests its checkout representation.
            self.assertEqual(MODULE.digest(root / "CLAUDE.md"), expected)
            (root / "AGENTS.md").unlink()
            self.assertEqual(MODULE.digest(root / "CLAUDE.md"), expected)

    def test_downloaded_zip_checks_without_git_and_reports_corrupt_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "tools").mkdir()
            shutil.copyfile(SOURCE, root / "tools/file-checksums.py")
            (root / "README.md").write_bytes(b"hello\n")
            ledger = root / "SHA256SUMS.txt"
            ledger.write_text("".join(
                f"{MODULE.digest(root / name)}  {name}\n"
                for name in ("README.md", "tools/file-checksums.py")), encoding="utf-8")
            command = [sys.executable, str(root / "tools/file-checksums.py")]
            verified = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(verified.returncode, 0, verified.stdout + verified.stderr)
            self.assertIn("2 resource checksums verified", verified.stdout)
            (root / "README.md").write_text("modified", encoding="utf-8")
            corrupt = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(corrupt.returncode, 1)
            self.assertIn("Checksum mismatch: README.md", corrupt.stdout)
            write = subprocess.run(command + ["--write"], capture_output=True, text=True)
            self.assertEqual(write.returncode, 1)
            self.assertIn("Git checkout", write.stdout)

    def test_malformed_duplicate_and_escaping_ledger_entries_rejected(self):
        checksum = "a" * 64
        with tempfile.TemporaryDirectory() as temporary:
            ledger = Path(temporary) / "SHA256SUMS.txt"
            for entry in ("../outside", "/outside", "C:/outside", "dir\\outside", "SHA256SUMS.txt"):
                with self.subTest(entry=entry):
                    ledger.write_text(f"{checksum}  {entry}\n", encoding="utf-8")
                    with self.assertRaises(ValueError):
                        MODULE.read_ledger(ledger)
            ledger.write_text(f"{checksum}  file\n{checksum}  file\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                MODULE.read_ledger(ledger)


if __name__ == "__main__":
    unittest.main()
