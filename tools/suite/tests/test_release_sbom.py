"""Trust-boundary tests for the offline SBOM/release extension.

Small release fixtures isolate the packaging verifier from inventory parsing.
The inventory tests separately inspect the actual committed production locks.
The read-only SBOM CI also generates/verifies a real full source installer.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import release_package
import release_sbom
import sbom_inventory

REPOSITORY = Path(__file__).resolve().parents[3]
VERSION = "q-pet-suite-sbom-fixture"


def minimal_inventory(repo: Path, commit: str, version: str, index: dict) -> dict:
    """A tiny inventory oracle for packaging tests; actual locks tested below."""
    return {"bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1, "components": [],
            "metadata": {"properties": sbom_inventory.properties({
                "qpet:source:commit": commit, "qpet:source:buildId": "fixture",
                "qpet:source:gitIndexSha256": sbom_inventory.sha256(sbom_inventory.canonical_json(index)),
                "qpet:sbom:coverageGaps": [{"code": "fixture", "scope": "test", "detail": "No inventory claimed"}],
            })}}


@unittest.skipUnless(shutil.which("git"), "Git required for an independently anchored release fixture")
class ReleaseTrustBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.base = Path(cls.temporary.name)
        cls.repo = cls.base / "repo"
        cls.repo.mkdir()
        cls.files = {name: b"committed fixture\n" for name in release_package.REQUIRED}
        for name in release_package.VENDORS:
            cls.files[f"vendor/{name}/source.txt"] = b"vendored fixture\n"
        cls.files["tools/New-QPetReleasePackage.ps1"] = (REPOSITORY / "tools/New-QPetReleasePackage.ps1").read_bytes()
        cls.files["vendor/astrbot/link.txt"] = b"source.txt"
        cls.files["SHA256SUMS.txt"] = "".join(
            hashlib.sha256(payload).hexdigest() + "  " + name + "\n" for name, payload in sorted(cls.files.items())).encode()
        for name, payload in cls.files.items():
            path = cls.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
        def git(*args):
            return subprocess.check_output(["git", "-C", str(cls.repo), *args], stderr=subprocess.PIPE).decode().strip()
        git("init", "--quiet")
        git("config", "core.autocrlf", "false")
        git("add", ".")
        blob = git("hash-object", "vendor/astrbot/link.txt")
        git("update-index", "--cacheinfo", "120000", blob, "vendor/astrbot/link.txt")
        git("-c", "user.name=SBOM boundary test", "-c", "user.email=test@example.invalid", "commit", "--quiet", "-m", "Fixture")
        cls.commit = git("rev-parse", "HEAD")
        release_package.export_index(cls.repo, cls.commit, cls.base / "index.json")
        cls.index = json.loads((cls.base / "index.json").read_text())
        cls.files["RELEASE-GIT-INDEX.json"] = json.dumps(cls.index).encode()
        cls.files["RELEASE-MANIFEST.json"] = json.dumps({
            "schemaVersion": 1, "product": "Q-PET Suite", "version": VERSION, "target": "Windows x64",
            "packageType": "Integrated source installer", "sourceMode": "Vendor", "commit": cls.commit,
            "branch": "main", "createdUtc": "2026-12-01T00:00:00.0000000Z",
            "components": ["Q-PET", "LLBot", "AstrBot", "MaiBot"],
            "vendoredSources": list(release_package.VENDORS),
            "firstRun": "Extract the ZIP and run Install-QPetSuite.cmd. The installer builds the vendored sources and prepares private runtimes.",
            "credentials": "No API keys, QQ login state, databases, logs, or local runtime state are included.",
        }).encode()
        template = cls.files["tools/New-QPetReleasePackage.ps1"].decode("utf-8-sig").replace("\r\n", "\n")
        cls.files["START-HERE.txt"] = re.search(r"(?m)^\$startHere=@'\n(.*?)\n'@", template, re.S)[1].encode()
        cls.sbom = cls.base / "fixture.sbom.cdx.json"
        release_sbom.write_json(cls.sbom, minimal_inventory(cls.repo, cls.commit, VERSION, cls.index))

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def setUp(self):
        self.case = tempfile.TemporaryDirectory(dir=self.base)
        self.addCleanup(self.case.cleanup)
        self.case_path = Path(self.case.name)
        self.builder = patch.object(sbom_inventory, "create", side_effect=minimal_inventory)
        self.builder.start()
        self.addCleanup(self.builder.stop)

    def archive(self, files=None):
        output = self.case_path / "release.zip"
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, payload in (files or self.files).items():
                archive.writestr(release_package.PREFIX + name, payload)
        return output

    def verify(self, path, *, sbom=None, **kwargs):
        return release_sbom.verify_release(path, sbom or self.sbom, self.commit, VERSION, **kwargs)

    def test_real_git_anchor_accepts_safe_git_link_as_literal_on_windows(self):
        result = self.verify(self.archive(), repository=self.repo)
        self.assertEqual(result["result"], "passed")
        self.assertEqual(result["generatedMetadata"]["staticFieldsAndInstructions"], "matched-trusted-source-template")

    def test_no_external_anchor_cannot_self_certify(self):
        with self.assertRaisesRegex(ValueError, "external trust anchor"):
            self.verify(self.archive())

    def test_external_sbom_digest_can_replace_git_access(self):
        result = self.verify(self.archive(), expected_sbom_sha256=release_sbom.sha256_file(self.sbom))
        self.assertTrue(result["trustAnchor"]["independentlyApprovedSbomSha256"])

    def test_tamper_missing_extra_and_private_file_are_rejected(self):
        for change in ("tamper", "missing", "extra", "private"):
            files = dict(self.files)
            if change == "tamper":
                files["Install-QPetSuite.cmd"] += b"injected"
            elif change == "missing":
                del files["vendor/astrbot/source.txt"]
            else:
                files["extra.txt" if change == "extra" else ".RUNTIME/credentials.json"] = b"unexpected"
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.verify(self.archive(files), repository=self.repo)

    def test_resealed_forged_ledger_is_not_proof_of_the_trusted_commit(self):
        files = dict(self.files)
        files["Install-QPetSuite.cmd"] = b"forged source but internally consistent"
        tracked = {name: payload for name, payload in files.items() if name not in release_package.GENERATED and name != "SHA256SUMS.txt"}
        files["SHA256SUMS.txt"] = "".join(hashlib.sha256(payload).hexdigest() + "  " + name + "\n"
                                          for name, payload in sorted(tracked.items())).encode()
        index = copy.deepcopy(self.index)
        for name in index["files"]:
            payload = files[name]
            index["files"][name]["blob"] = hashlib.sha1(b"blob " + str(len(payload)).encode() + b"\0" + payload).hexdigest()
        files["RELEASE-GIT-INDEX.json"] = json.dumps(index).encode()
        archive = self.archive(files)
        self.assertGreater(release_package.verify(archive, self.commit, VERSION), 0)  # Legacy internal consistency alone passes.
        with self.assertRaisesRegex(ValueError, "externally trusted commit"):
            self.verify(archive, repository=self.repo)
        with self.assertRaisesRegex(ValueError, "SBOM identity/content"):
            self.verify(archive, expected_sbom_sha256=release_sbom.sha256_file(self.sbom))

    def test_generated_instructions_and_manifest_static_fields_are_bound(self):
        for change in ("instructions", "firstRun", "schemaVersion"):
            files = dict(self.files)
            if change == "instructions":
                files["START-HERE.txt"] += b"\nRun an unrelated installer."
            else:
                manifest = json.loads(files["RELEASE-MANIFEST.json"])
                manifest[change] = True if change == "schemaVersion" else "Run an unrelated installer."
                files["RELEASE-MANIFEST.json"] = json.dumps(manifest).encode()
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "trusted source template"):
                self.verify(self.archive(files), repository=self.repo)

    def test_sbom_and_release_metadata_identity_must_match(self):
        for change in ("version", "commit", "createdUtc"):
            files = dict(self.files)
            manifest = json.loads(files["RELEASE-MANIFEST.json"])
            manifest[change] = "wrong"
            files["RELEASE-MANIFEST.json"] = json.dumps(manifest).encode()
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.verify(self.archive(files), repository=self.repo)
        mutated = json.loads(self.sbom.read_text())
        mutated["version"] = True  # Python bool == int is not sufficient for exact JSON identity.
        bad = self.case_path / "mutated.json"
        release_sbom.write_json(bad, mutated)
        with self.assertRaisesRegex(ValueError, "SBOM identity/content"):
            self.verify(self.archive(), sbom=bad, repository=self.repo)

    def test_external_digest_covers_whole_original_archive(self):
        archive = self.archive()
        with self.assertRaisesRegex(ValueError, "archive SHA-256"):
            self.verify(archive, repository=self.repo, expected_archive_sha256="0" * 64)
        good = self.verify(archive, repository=self.repo, expected_archive_sha256=release_sbom.sha256_file(archive))
        self.assertTrue(good["trustAnchor"]["independentlyApprovedArchiveSha256"])

    def test_extracted_directory_reuses_ledger_and_rejects_extra_empty_directory(self):
        root = self.case_path / "Q-PET-Suite"
        root.mkdir()
        for name, payload in self.files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
        self.assertEqual(self.verify(root, repository=self.repo)["inputKind"], "directory")
        (root / "extra-empty").mkdir()
        with self.assertRaisesRegex(ValueError, "extra empty"):
            self.verify(root, repository=self.repo)

    @unittest.skipIf(os.name == "nt", "Creating real symlinks may require Developer Mode; literal Git links are covered on Windows")
    def test_directory_symlink_target_is_hashed_without_following(self):
        root = self.case_path / "Q-PET-Suite"
        root.mkdir()
        for name, payload in self.files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
        link = root / "vendor/astrbot/link.txt"
        link.unlink()
        link.symlink_to("source.txt")
        self.assertEqual(self.verify(root, repository=self.repo)["result"], "passed")
        link.unlink()
        link.symlink_to(self.sbom)
        with self.assertRaises(ValueError):
            self.verify(root, repository=self.repo)

    def test_cli_failure_writes_failed_evidence_and_nonzero(self):
        output = self.case_path / "failure.json"
        result = subprocess.run([sys.executable, str(REPOSITORY / "tools/suite/release_sbom.py"), "verify-release",
                                 str(self.archive()), "--sbom", str(self.sbom), "--commit", self.commit,
                                 "--version", VERSION, "--output", str(output)], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(output.read_text())["result"], "failed")


class ArchivePathBoundaryTests(unittest.TestCase):
    def inspect(self, names):
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, "w") as archive:
            for name in names:
                archive.writestr("Q-PET-Suite/" + name, b"contents")
        payload.seek(0)
        with zipfile.ZipFile(payload) as archive:
            return release_sbom.inspect_zip(archive)

    def test_implicit_windows_directory_case_and_file_ancestor_conflicts(self):
        for names in (["Foo", "foo/child.txt"], ["Dir/a.txt", "dir/b.txt"], ["file", "file/child"]):
            with self.subTest(names=names), self.assertRaises(ValueError):
                self.inspect(names)

    def test_noncanonical_traversal_ads_devices_and_duplicates(self):
        for name in ("../outside", "a/./file", "a//file", "C:/file", "file:stream", "CON.txt", "LPT9", "a/file.", "a/file "):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.inspect([name])
        with self.assertRaises(ValueError):
            self.inspect(["a.txt", "A.txt"])

    def test_special_archive_member_is_rejected_before_reading(self):
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, "w") as archive:
            entry = zipfile.ZipInfo("Q-PET-Suite/pipe")
            entry.create_system, entry.external_attr = 3, (stat.S_IFIFO | 0o600) << 16
            archive.writestr(entry, b"")
        payload.seek(0)
        with zipfile.ZipFile(payload) as archive, self.assertRaisesRegex(ValueError, "special/device"):
            release_sbom.inspect_zip(archive)


@unittest.skipUnless(shutil.which("git"), "Git required for actual immutable production inputs")
class ActualLockInventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.commit = subprocess.check_output(["git", "-C", str(REPOSITORY), "rev-parse", "HEAD"], text=True).strip()
        cls.bom = release_sbom.generate(REPOSITORY, cls.commit, "q-pet-suite-inventory-test")
        cls.meta = sbom_inventory.property_map(cls.bom["metadata"])

    def test_actual_production_managers_and_all_four_python_contexts(self):
        components = self.bom["components"]
        paths = {sbom_inventory.property_map(item).get("qpet:lock:path") for item in components}
        self.assertIn("vendor/maibot/dashboard/bun.lock", paths)
        self.assertIn("vendor/astrbot/dashboard/pnpm-lock.yaml", paths)
        self.assertNotIn("vendor/maibot/dashboard/pnpm-lock.yaml", paths)
        self.assertIn("desktop/package-lock.json", paths)
        for component in ("astrbot", "maibot"):
            for platform in ("windows", "linux"):
                self.assertIn(f"patches/python/{component}-{platform}.lock.txt", paths)
        self.assertGreater(len(components), 2000)

    def test_yarn_patch_identity_and_checksum_semantics_are_not_misrepresented(self):
        patched = [item for item in self.bom["components"]
                   if "@patch:" in sbom_inventory.property_map(item).get("qpet:lock:resolution", "")]
        self.assertEqual({item["name"] for item in patched}, {"fsevents", "typescript"})
        for item in patched:
            self.assertNotIn("purl", item)
            self.assertNotIn("hashes", item)

    def test_python_hash_alternatives_and_local_dashboard_are_not_claimed_as_binaries(self):
        python = [item for item in self.bom["components"]
                  if sbom_inventory.property_map(item).get("qpet:component:kind") == "python-package"]
        for item in python:
            props = sbom_inventory.property_map(item)
            self.assertNotIn("hashes", item)
            if item["name"] == "maibot-dashboard":
                self.assertNotIn("qpet:lock:allowedDistributionSha256", props)
                self.assertEqual(props["qpet:artifact:kind"], "local-built-dashboard-wheel")
            else:
                self.assertGreater(len(json.loads(props["qpet:lock:allowedDistributionSha256"])), 0)

    def test_unknown_licenses_and_missing_coverage_stay_explicit(self):
        unknown = [item for item in self.bom["components"]
                   if sbom_inventory.property_map(item).get("qpet:license:status") == "unknown"]
        self.assertGreater(len(unknown), 0)
        self.assertTrue(all("licenses" not in item for item in unknown))
        gaps = {item["code"] for item in json.loads(self.meta["qpet:sbom:coverageGaps"])}
        self.assertIn("private-and-dynamic-plugins-excluded", gaps)
        self.assertIn("dotnet-implicit-framework-inventory", gaps)
        self.assertIn("electron-binary-download", gaps)
        self.assertEqual(self.bom["compositions"][0]["aggregate"], "incomplete")

    def test_dependency_references_are_known_and_contexts_stay_distinct(self):
        refs = {item["bom-ref"] for item in self.bom["components"]} | {self.bom["metadata"]["component"]["bom-ref"]}
        self.assertEqual(len(refs), len(self.bom["components"]) + 1)
        for dependency in self.bom["dependencies"]:
            self.assertIn(dependency["ref"], refs)
            self.assertTrue(set(dependency["dependsOn"]).issubset(refs))

    def test_bun_jsonc_does_not_treat_url_comment_characters_as_syntax(self):
        parsed = sbom_inventory.jsonc_object(b'{"url":"https://example.invalid/a//b",/* c */"values":["x,]",],}')
        self.assertEqual(parsed, {"url": "https://example.invalid/a//b", "values": ["x,]"]})
        with self.assertRaisesRegex(ValueError, "Duplicate JSON"):
            sbom_inventory.jsonc_object(b'{"a":1,"a":2}')


if __name__ == "__main__":
    unittest.main()
