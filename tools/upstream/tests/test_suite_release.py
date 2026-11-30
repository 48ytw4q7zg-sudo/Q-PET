import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from tools.suite.release_package import GENERATED, PREFIX, REQUIRED, VENDORS
from tools.upstream.suite_release import REPOSITORY, ReleaseError, official_index, select_release, staged_source, verify_package, windows_source_path, require_successor

COMMIT = "9d62439" + "a" * 33
TAG = "q-pet-suite-2026.11.30-9d62439"


def fixture_metadata(size, digest):
    name = f"Q-PET-Suite-{TAG}-Windows-x64.zip"
    return {
        "draft": False, "prerelease": False, "tag_name": TAG, "target_commitish": "main",
        "assets": [{"name": name, "state": "uploaded", "digest": "sha256:" + digest,
                    "size": size, "browser_download_url": f"https://github.com/{REPOSITORY}/releases/download/{TAG}/{name}"}],
    }


def fixture_package(path):
    files = {name: b"fixture" for name in REQUIRED | {f"vendor/{name}/fixture" for name in VENDORS}}
    files["SHA256SUMS.txt"] = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n"
                                     for name, data in sorted(files.items())).encode()
    index = {"schemaVersion": 1, "commit": COMMIT, "files": {
        name: {"mode": "100644", "blob": hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()}
        for name, data in files.items()}}
    files.update({
        "RELEASE-GIT-INDEX.json": json.dumps(index).encode(),
        "RELEASE-MANIFEST.json": json.dumps({"commit": COMMIT, "version": TAG,
                                             "sourceMode": "Vendor", "target": "Windows x64"}).encode(),
        "START-HERE.txt": b"fixture",
    })
    assert GENERATED <= set(files)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zip_file:
        for name, content in files.items():
            zip_file.writestr(PREFIX + name, content)
    return index


class SuiteReleaseTests(unittest.TestCase):
    def test_whole_release_requires_descendant_or_same_commit(self):
        before = "a" * 40
        class Client:
            value = {"status": "ahead", "ahead_by": 1, "behind_by": 0,
                "base_commit": {"sha": before}, "merge_base_commit": {"sha": before}}
            def get_json(self, url): return self.value
        client = Client()
        require_successor(client, before, COMMIT)
        require_successor(client, before, before)
        for field, value in (("status", "behind"), ("status", "diverged"), ("behind_by", 1), ("merge_base_commit", {"sha": "c" * 40})):
            original = client.value.copy()
            client.value = {**original, field: value}
            with self.assertRaises(ReleaseError): require_successor(client, before, COMMIT)
            client.value = original

    def test_asset_metadata_is_strict_and_tag_uses_resolved_commit(self):
        release = fixture_metadata(402276227, "8" * 64)
        self.assertEqual(select_release(release, COMMIT).size, 402276227)
        with self.assertRaises(ReleaseError):
            select_release(release, "d" * 40)
        release["assets"][0]["browser_download_url"] = "https://example.org/archive.zip"
        with self.assertRaises(ReleaseError):
            select_release(release, COMMIT)

    def test_duplicate_asset_missing_digest_and_unpublished_are_rejected(self):
        for action in (lambda r: r["assets"].append(r["assets"][0]),
                       lambda r: r["assets"][0].pop("digest"), lambda r: r.update(draft=True),
                       lambda r: r.update(prerelease=True)):
            with self.subTest(action=action):
                release = fixture_metadata(8, "8" * 64)
                action(release)
                with self.assertRaises(ReleaseError):
                    select_release(release, COMMIT)

    def test_valid_zip_requires_external_tree_and_official_checksum(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "suite.zip"
            index = fixture_package(path)
            asset = select_release(fixture_metadata(path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest()), COMMIT)
            self.assertEqual(verify_package(path, asset, index), len(REQUIRED) + len(VENDORS))
            index["files"]["Install-QPetSuite.cmd"]["mode"] = "100755"
            with self.assertRaisesRegex(ReleaseError, "complete tree"):
                verify_package(path, asset, index)
            corrupt = bytearray(path.read_bytes())
            corrupt[0] ^= 1
            path.write_bytes(corrupt)
            with self.assertRaisesRegex(ReleaseError, "SHA-256"):
                verify_package(path, asset, index)


    def test_stage_new_private_directory_and_never_replace_an_existing_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "suite.zip"
            index = fixture_package(path)
            asset = select_release(fixture_metadata(path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest()), COMMIT)
            dest = Path(tmp) / "candidate"
            staged_source(path, dest, asset, index)
            self.assertEqual((dest / "Start-QPetSuite.cmd").read_bytes(), b"fixture")
            with self.assertRaises(FileExistsError):
                staged_source(path, dest, asset, index)

    def test_windows_paths_and_truncated_official_tree(self):
        for path in ["../evil", "/absolute", "c:relative", "a/CON.dat", "a/.git/config", "a/x.", "a\\b"]:
            with self.subTest(path=path), self.assertRaises(ReleaseError):
                windows_source_path(path)
        tree_sha = "a" * 40
        class Client:
            def get_json(self, url):
                if url.endswith(COMMIT):
                    return {"sha": COMMIT, "tree": {"sha": tree_sha}}
                return {"sha": tree_sha, "truncated": True, "tree": []}
        with self.assertRaisesRegex(ReleaseError, "complete immutable"):
            official_index(Client(), COMMIT)


if __name__ == "__main__":
    unittest.main()
