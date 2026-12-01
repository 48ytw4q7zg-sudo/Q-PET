from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import manage
from upstream_lib import (API, Blocked, OfficialClient, OfficialHTTPError, UpdateError, check_compatibility, discover,
    git, json_bytes, license_contract, merge_trees, read_git_tree, rebuild_component_lock,
    require_manifest_compatibility, resolve_tag, satisfies, snapshot, stable_version,
    tree_digest, validate_tree, write_tree)


class FixtureClient:
    def __init__(self, values=None, downloads=None):
        self.values, self.downloads = values or {}, downloads or {}
        self.calls = []

    def get_json(self, url):
        self.calls.append(url)
        if url not in self.values:
            raise UpdateError("Fixture official response is unavailable.")
        if isinstance(self.values[url], Exception):
            raise self.values[url]
        return copy.deepcopy(self.values[url])

    def download(self, url, expected=None, algorithm="sha256"):
        self.calls.append(url)
        data = self.downloads[url]
        if expected and hashlib.new(algorithm, data).hexdigest() != expected:
            raise UpdateError("Official artifact digest did not match registry/release metadata.")
        return data, hashlib.sha256(data).hexdigest()


def tree(**files):
    return {key: ("100644", value.encode()) for key, value in files.items()}


def source_fixture(repository, commit, files):
    root = "a" * 40
    entries = [{"path": path, "type": "blob", "mode": mode,
                "sha": hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()}
               for path, (mode, data) in files.items()]
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for path, (_, data) in files.items():
            archive.writestr(repository.split("/")[-1] + "-" + commit + "/" + path, data)
    url = f"https://codeload.github.com/{repository}/zip/{commit}"
    return FixtureClient({API + f"repos/{repository}/git/commits/{commit}": {"sha": commit, "tree": {"sha": root}},
                          API + f"repos/{repository}/git/trees/{root}?recursive=1": {"sha": root, "tree": entries}}, {url: output.getvalue()})


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.base = tree(**{"source.py": "first\nsecond\nthird\nfourth\n", "removed.txt": "upstream\n"})

    def test_actual_git_preserves_local_edit_new_file_and_upstream_deletion(self):
        local = {**self.base, **tree(**{"source.py": "LOCAL\nsecond\nthird\nfourth\n", "integration.py": "local bridge\n"})}
        upstream = tree(**{"source.py": "first\nsecond\nthird\nUPSTREAM\n"})
        merged = merge_trees(self.base, local, upstream)
        self.assertEqual(merged["source.py"][1], b"LOCAL\nsecond\nthird\nUPSTREAM\n")
        self.assertEqual(merged["integration.py"][1], b"local bridge\n")
        self.assertNotIn("removed.txt", merged)

    def test_conflicting_content_is_not_overwritten(self):
        with self.assertRaisesRegex(Blocked, "Three-way merge conflict"):
            merge_trees(self.base, {**self.base, **tree(**{"source.py": "local\n"})}, {**self.base, **tree(**{"source.py": "upstream\n"})})

    def test_upstream_deletion_of_local_change_blocks(self):
        with self.assertRaises(Blocked):
            merge_trees(self.base, {**self.base, **tree(**{"removed.txt": "private integration\n"})}, tree(**{"source.py": self.base["source.py"][1].decode()}))

    def test_rename_carries_local_patch(self):
        local = {**self.base, **tree(**{"source.py": "LOCAL\nsecond\nthird\nfourth\n"})}
        upstream = {"renamed.py": self.base["source.py"], "removed.txt": self.base["removed.txt"]}
        result = merge_trees(self.base, local, upstream)
        self.assertNotIn("source.py", result)
        self.assertTrue(result["renamed.py"][1].startswith(b"LOCAL"))

    def test_tree_read_and_symbolic_mode_from_real_local_git_repo(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            git(repo, "init", "--quiet")
            (repo / "vendor/source").mkdir(parents=True)
            (repo / "vendor/source/AGENTS.md").write_text("guidance\n")
            (repo / "vendor/source/CLAUDE.md").write_text("AGENTS.md")
            git(repo, "add", "--", "vendor")
            blob = git(repo, "hash-object", "-w", "--stdin", data=b"AGENTS.md").stdout.decode().strip()
            git(repo, "update-index", "--cacheinfo", "120000," + blob + ",vendor/source/CLAUDE.md")
            git(repo, "-c", "user.name=fixture", "-c", "user.email=test@example.invalid", "commit", "--quiet", "-m", "fixture")
            result = read_git_tree(repo, "HEAD", "vendor/source")
            self.assertEqual(result["CLAUDE.md"], ("120000", b"AGENTS.md"))
            self.assertEqual(tree_digest(result), tree_digest(dict(reversed(list(result.items())))))

    def test_unsafe_paths_links_and_submodules_block(self):
        for bad in (tree(**{"../outside": "x"}), tree(**{"C:/outside": "x"}), tree(**{"A/x": "a", "a/y": "b"}),
                    tree(**{"NUL.txt": "x"}), {"outside": ("120000", b"../../outside")},
                    {"submodule": ("160000", b"abc")}, {"a": ("120000", b"b"), "b": ("120000", b"a")},
                    tree(**{".git/config": "x"})):
            with self.subTest(bad=list(bad)), self.assertRaises(Blocked):
                validate_tree(bad)


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.repository = "Owner/Project"
        self.spec = {"version": "1.0.0", "sourceCommit": "1" * 40}
        self.policy = {"repository": self.repository, "directory": "vendor/source", "strategy": "github-releases"}

    def test_strict_stable_version(self):
        for value in ("v1.2.3", "1.2.3"):
            self.assertEqual(stable_version(value), (1, 2, 3))
        for value in ("v1.2.3-beta.2", "1.2.3+build", "1.2", "v01.2.3", "latest"):
            self.assertIsNone(stable_version(value))

    def test_mislabelled_prerelease_filtered_and_annotated_tag_resolved(self):
        releases = [{"tag_name": "v1.1.0-beta.1", "prerelease": False, "id": 1}, {"tag_name": "v1.0.1", "prerelease": False, "id": 2}]
        client = FixtureClient({API + "repos/Owner/Project/releases?per_page=100&page=1": releases,
            API + "repos/Owner/Project/git/ref/tags/v1.0.1": {"object": {"sha": "2" * 40, "type": "tag"}},
            API + "repos/Owner/Project/git/tags/" + "2" * 40: {"object": {"sha": "3" * 40, "type": "commit"}}})
        row = discover(client, "fixture", self.spec, self.policy)
        self.assertEqual(row["candidateVersion"], "1.0.1")
        self.assertEqual(row["candidateCommit"], "3" * 40)
        self.assertEqual(row["releaseId"], 2)

    def test_pagination_reaches_stable_release(self):
        client = FixtureClient({API + "repos/Owner/Project/releases?per_page=100&page=1": [{"tag_name": "v2.0.0-beta.1"}] * 100,
            API + "repos/Owner/Project/releases?per_page=100&page=2": [{"tag_name": "v1.0.0"}],
            API + "repos/Owner/Project/git/ref/tags/v1.0.0": {"object": {"sha": "1" * 40, "type": "commit"}}})
        self.assertEqual(discover(client, "fixture", self.spec, self.policy)["status"], "current")

    def test_retag_and_downgrade_refused(self):
        for tag, commit in (("v1.0.0", "2" * 40), ("v0.9.0", "1" * 40)):
            client = FixtureClient({API + "repos/Owner/Project/releases?per_page=100&page=1": [{"tag_name": tag}],
                API + "repos/Owner/Project/git/ref/tags/" + tag: {"object": {"sha": commit, "type": "commit"}}})
            with self.assertRaises(Blocked):
                discover(client, "fixture", self.spec, self.policy)

    def test_npm_stable_channel_requires_matching_tag(self):
        policy = {**self.policy, "strategy": "npm-tags", "package": "@owner/plugin"}
        values = {"https://registry.npmjs.org/@owner/plugin": {"versions": {"1.0.0": {}, "1.0.1": {}, "1.1.0-beta": {}}, "dist-tags": {"latest": "1.0.1"}},
                  API + "repos/Owner/Project/tags?per_page=100&page=1": [{"name": "v1.0.1"}],
                  API + "repos/Owner/Project/git/ref/tags/v1.0.1": {"object": {"type": "commit", "sha": "2" * 40}}}
        self.assertEqual(discover(FixtureClient(values), "fixture", self.spec, policy)["candidateVersion"], "1.0.1")
        values[API + "repos/Owner/Project/tags?per_page=100&page=1"] = []
        with self.assertRaises(Blocked):
            discover(FixtureClient(values), "fixture", self.spec, policy)


class SnapshotTests(unittest.TestCase):
    def test_immutable_blobs_and_excluded_native_bundle(self):
        files = {**tree(**{"LICENSE": "license", "src/main.ts": "source", "native/production/private.node": "native"}), "guide": ("120000", b"LICENSE")}
        client = source_fixture("Owner/Project", "1" * 40, files)
        result, proof = snapshot(client, "Owner/Project", "1" * 40, ["native/production"])
        self.assertNotIn("native/production/private.node", result)
        self.assertEqual(result["guide"][0], "120000")
        self.assertEqual(proof["upstreamTreeSha256"], tree_digest(result))

    def test_archive_mismatch_refused(self):
        client = source_fixture("Owner/Project", "1" * 40, tree(main="verified"))
        key = API + "repos/Owner/Project/git/trees/" + "a" * 40 + "?recursive=1"
        client.values[key]["tree"][0]["sha"] = "0" * 40
        with self.assertRaises(UpdateError):
            snapshot(client, "Owner/Project", "1" * 40, [])

    def test_archive_eol_conversion_requires_exact_original_git_hash(self):
        files = tree(**{"script.cmd": "line one\nline two\n"})
        client = source_fixture("Owner/Project", "1" * 40, files)
        url = next(iter(client.downloads))
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            archive.writestr("Project-" + "1" * 40 + "/script.cmd", b"line one\r\nline two\r\n")
        client.downloads[url] = output.getvalue()
        actual, _ = snapshot(client, "Owner/Project", "1" * 40, [])
        self.assertEqual(actual, files)


class LockTests(unittest.TestCase):
    def setUp(self):
        self.current = {"version": "1.0.0", "sourceCommit": "1" * 40, "repository": "https://github.com/Owner/Project",
                        "artifact": {"url": "old", "sha256": "old"}, "license": {"sourceUrl": "https://github.com/Owner/Project/blob/" + "1" * 40 + "/LICENSE"}, "localSetting": "retain"}
        self.row = {"candidateVersion": "1.0.1", "candidateCommit": "2" * 40, "releaseUrl": "https://github.com/Owner/Project/releases/tag/v1.0.1", "tag": "v1.0.1", "releaseId": 10}
        self.provenance = {"sourceArchiveUrl": "https://codeload.github.com/Owner/Project/zip/" + "2" * 40, "sourceArchiveSha256": "3" * 64}

    def test_pypi_lock_rebuilds_both_verified_artifacts_and_preserves_fields(self):
        entries, downloads = [], {}
        for name, package_type in (("project-1.0.1-py3-none-any.whl", "bdist_wheel"), ("project-1.0.1.tar.gz", "sdist")):
            url, data = "https://files.pythonhosted.org/" + name, name.encode()
            entries.append({"filename": name, "packagetype": package_type, "url": url, "digests": {"sha256": hashlib.sha256(data).hexdigest()}})
            downloads[url] = data
        metadata_url = "https://pypi.org/pypi/project/1.0.1/json"
        client = FixtureClient({metadata_url: {"info": {"name": "project", "version": "1.0.1"}, "urls": entries}}, downloads)
        result = rebuild_component_lock(client, self.current, {"artifactStrategy": "pypi", "package": "project"}, self.row, self.provenance, tree(main="x"))
        self.assertEqual(result["version"], "1.0.1")
        self.assertEqual(result["sourceCommit"], "2" * 40)
        self.assertEqual(result["metadataUrl"], metadata_url)
        self.assertEqual(result["localSetting"], "retain")
        self.assertIn("2" * 40, result["license"]["sourceUrl"])
        self.assertEqual(result["sourceArtifact"]["sha256"], hashlib.sha256(b"project-1.0.1.tar.gz").hexdigest())
        self.assertEqual(self.current["version"], "1.0.0")
        entries[0]["digests"]["sha256"] = "0" * 64
        with self.assertRaises(UpdateError):
            rebuild_component_lock(client, self.current, {"artifactStrategy": "pypi", "package": "project"}, self.row, self.provenance, tree(main="x"))

    def test_npm_integrity_and_source_identity_required(self):
        url, data = "https://registry.npmjs.org/@owner/plugin/-/plugin-1.0.1.tgz", b"registry package"
        metadata_url = "https://registry.npmjs.org/@owner/plugin/1.0.1"
        metadata = {"name": "@owner/plugin", "version": "1.0.1", "gitHead": "2" * 40, "dist": {"tarball": url, "integrity": "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()}}
        client = FixtureClient({metadata_url: metadata}, {url: data})
        result = rebuild_component_lock(client, self.current, {"artifactStrategy": "npm", "package": "@owner/plugin"}, self.row, self.provenance, tree(main="x"))
        self.assertEqual(result["artifact"]["sha256"], hashlib.sha256(data).hexdigest())
        metadata["gitHead"] = "4" * 40
        with self.assertRaises(Blocked):
            rebuild_component_lock(client, self.current, {"artifactStrategy": "npm", "package": "@owner/plugin"}, self.row, self.provenance, tree(main="x"))

    def test_github_asset_digest_and_release_identity(self):
        url, data = "https://github.com/Owner/Project/releases/download/v1.0.1/desktop.zip", b"zip fixture"
        metadata_url = API + "repos/Owner/Project/releases/tags/v1.0.1"
        client = FixtureClient({metadata_url: {"id": 10, "tag_name": "v1.0.1", "assets": [{"name": "desktop.zip", "browser_download_url": url, "digest": "sha256:" + hashlib.sha256(data).hexdigest()}]}}, {url: data})
        policy = {"artifactStrategy": "github-asset", "repository": "Owner/Project", "assetName": "desktop.zip"}
        result = rebuild_component_lock(client, self.current, policy, self.row, self.provenance, tree(main="x"))
        self.assertEqual(result["artifact"]["filename"], "desktop.zip")
        client.values[metadata_url]["id"] = 11
        with self.assertRaises(UpdateError):
            rebuild_component_lock(client, self.current, policy, self.row, self.provenance, tree(main="x"))

    def fallback_fixture(self, package_name="@owner/plugin", package_version="1.0.1"):
        archive = io.BytesIO()
        package = json_bytes({"name": package_name, "version": package_version})
        with tarfile.open(fileobj=archive, mode="w:gz") as output:
            item = tarfile.TarInfo("package/package.json")
            item.size = len(package)
            output.addfile(item, io.BytesIO(package))
        data = archive.getvalue()
        package_url = "https://github.com/Owner/Project/releases/download/v1.0.1/owner-plugin-1.0.1.tgz"
        manifest_url = "https://github.com/Owner/Project/releases/download/v1.0.1/github-source.json"
        declaration = {"name": "@owner/plugin", "version": "1.0.1", "github": {"tag": "v1.0.1", "asset": "owner-plugin-1.0.1.tgz", "integrity": "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()}}
        manifest_data = json_bytes(declaration)
        metadata_url = API + "repos/Owner/Project/releases/tags/v1.0.1"
        registry_url = "https://registry.npmjs.org/@owner/plugin/1.0.1"
        release = {"id": 10, "tag_name": "v1.0.1", "assets": [
            {"name": "github-source.json", "browser_download_url": manifest_url, "digest": "sha256:" + hashlib.sha256(manifest_data).hexdigest()},
            {"name": "owner-plugin-1.0.1.tgz", "browser_download_url": package_url, "digest": "sha256:" + hashlib.sha256(data).hexdigest()}]}
        values = {registry_url: OfficialHTTPError(404), metadata_url: release,
                  API + "repos/Owner/Project/git/ref/tags/v1.0.1": {"object": {"type": "commit", "sha": "2" * 40}}}
        policy = {"artifactStrategy": "npm", "package": "@owner/plugin", "repository": "Owner/Project",
                  "releaseFallback": {"assetNameTemplate": "owner-plugin-{version}.tgz", "sourceManifestAsset": "github-source.json"}}
        source = tree(**{"package.json": json.dumps({"name": "@owner/plugin", "version": "1.0.1"})})
        return FixtureClient(values, {package_url: data, manifest_url: manifest_data}), policy, source, registry_url

    def test_explicit_github_npm_fallback_binds_tag_and_both_digests(self):
        client, policy, source, _ = self.fallback_fixture()
        result = rebuild_component_lock(client, self.current, policy, self.row, self.provenance, source)
        self.assertEqual(result["artifact"]["source"], "github-release")
        self.assertEqual(result["artifact"]["kind"], "tgz")
        self.assertEqual(result["sourceManifest"]["sourceCommit"], "2" * 40)
        self.assertEqual(result["sourceManifest"]["sourceCommitBinding"], "verified-release-tag")
        self.assertTrue(result["artifact"]["integrity"].startswith("sha512-"))
        tag_url = API + "repos/Owner/Project/git/ref/tags/v1.0.1"
        client.values[tag_url]["object"]["sha"] = "3" * 40
        with self.assertRaisesRegex(Blocked, "immutable source commit"):
            rebuild_component_lock(client, self.current, policy, self.row, self.provenance, source)

    def test_fallback_refuses_wrong_package_version_and_does_not_mask_registry_auth_errors(self):
        client, policy, source, registry_url = self.fallback_fixture(package_version="1.0.0")
        with self.assertRaisesRegex(Blocked, "package identity"):
            rebuild_component_lock(client, self.current, policy, self.row, self.provenance, source)
        client.values[registry_url] = OfficialHTTPError(403)
        client.calls.clear()
        with self.assertRaises(OfficialHTTPError):
            rebuild_component_lock(client, self.current, policy, self.row, self.provenance, source)
        self.assertEqual(client.calls, [registry_url])

    def test_fallback_requires_explicit_policy_and_valid_package_digest(self):
        client, policy, source, _ = self.fallback_fixture()
        without = dict(policy)
        without.pop("releaseFallback")
        with self.assertRaises(OfficialHTTPError):
            rebuild_component_lock(client, self.current, without, self.row, self.provenance, source)
        package_url = next(url for url in client.downloads if url.endswith(".tgz"))
        client.downloads[package_url] += b"altered artifact"
        with self.assertRaises(UpdateError):
            rebuild_component_lock(client, self.current, policy, self.row, self.provenance, source)


class CompatibilityTests(unittest.TestCase):
    def test_common_runtime_ranges_and_manifest(self):
        self.assertTrue(satisfies("24.0.0", ">=22.15"))
        self.assertTrue(satisfies("3.13", ">=3.12,<4"))
        self.assertTrue(satisfies("2.23.0", ">=2.23.0"))
        self.assertFalse(satisfies("2.23.0", ">=2.24.0"))
        self.assertFalse(satisfies("24.0.0", "invented>=22"))
        manifest = {"host_application": {"min_version": "1.4.8", "max_version": "1.4.99"}, "sdk": {"min_version": "2.23.0", "max_version": "2.23.99"}}
        require_manifest_compatibility(manifest, "1.4.9", "2.23.0")
        with self.assertRaises(Blocked):
            require_manifest_compatibility(manifest, "1.5.0", "2.23.0")

    def test_license_change_major_and_package_manager_blocked(self):
        package = {"version": "1.0.0", "license": "GPL-2.0", "engines": {"node": ">=22.15"}, "scripts": {"build": "tsc", "check": "tsc"}}
        base = tree(**{"LICENSE": "same license", "package.json": json.dumps(package)})
        new = {**base, **tree(**{"package.json": json.dumps({**package, "version": "1.0.1"})})}
        policy = {"allowedMajor": 1}
        lock = {"bootstrap": {}, "dependencies": {"node": {"major": 24, "version": "24.22.3"}}}
        check_compatibility("ntqq", policy, lock, base, new, {"candidateVersion": "1.0.1"}, {})
        with self.assertRaisesRegex(Blocked, "license"):
            check_compatibility("ntqq", policy, lock, base, {**new, **tree(LICENSE="new license")}, {"candidateVersion": "1.0.1"}, {})
        with self.assertRaisesRegex(Blocked, "major"):
            check_compatibility("ntqq", policy, lock, base, new, {"candidateVersion": "2.0.0"}, {})
        with self.assertRaisesRegex(Blocked, "package manager"):
            check_compatibility("ntqq", policy, lock, base, {**new, **tree(**{"package.json": json.dumps({**package, "version": "1.0.1", "packageManager": "npm@20.0.0"})})}, {"candidateVersion": "1.0.1"}, {})

    def test_node_compatibility_uses_exact_reviewed_patch(self):
        package = {"version": "1.0.1", "engines": {"node": ">=24.10.0,<25"},
                   "scripts": {"build": "tsc", "check": "tsc"}}
        incoming = tree(**{"LICENSE": "same license", "package.json": json.dumps(package)})
        lock = {"bootstrap": {}, "dependencies": {"node": {"major": 24, "version": "24.22.3"}}}
        check_compatibility("ntqq", {"allowedMajor": 1}, lock, incoming, incoming, {"candidateVersion": "1.0.1"}, {})
        future = {**incoming, **tree(**{"package.json": json.dumps({**package, "engines": {"node": ">=24.23.0"}})})}
        with self.assertRaisesRegex(Blocked, "Node"):
            check_compatibility("ntqq", {"allowedMajor": 1}, lock, incoming, future, {"candidateVersion": "1.0.1"}, {})
        del lock["dependencies"]["node"]["version"]
        with self.assertRaisesRegex(Blocked, "Node"):
            check_compatibility("ntqq", {"allowedMajor": 1}, lock, incoming, incoming, {"candidateVersion": "1.0.1"}, {})


class TransactionTests(unittest.TestCase):
    def fixture(self, root):
        repo = root / "source"
        repo.mkdir()
        git(repo, "init", "--quiet")
        policy = json.loads((Path(__file__).resolve().parents[3] / "deploy/upstream-policy.json").read_text())
        lock = {"bootstrap": {}, "components": {}, "verifiedOn": "2026-11-29"}
        for ident, component in policy["components"].items():
            path = repo / component["directory"]
            path.mkdir(parents=True)
            (path / "file.txt").write_text("baseline\n")
            lock["components"][ident] = {"version": "1.0.0", "sourceCommit": "1" * 40}
        (repo / "deploy").mkdir()
        (repo / "deploy/components.lock.json").write_bytes(json_bytes(lock))
        (repo / "third_party").mkdir()
        (repo / "third_party/UPSTREAMS.md").write_text("source manifest\n")
        (repo / "tools").mkdir()
        # Exercise the real parent repository's resource checksum generator.
        checksum = Path(__file__).resolve().parents[3] / "tools/file-checksums.py"
        (repo / "tools/file-checksums.py").write_bytes(checksum.read_bytes())
        (repo / "SHA256SUMS.txt").write_text("")
        (repo / ".gitignore").write_text("**/bin/\n")
        (repo / ".gitattributes").write_text("* -text\n")
        git(repo, "add", "--", ".")
        git(repo, "-c", "user.name=fixture", "-c", "user.email=test@example.invalid", "commit", "--quiet", "-m", "baseline")
        base = git(repo, "rev-parse", "HEAD").stdout.decode().strip()
        rows = [{"id": ident, "candidateVersion": "1.0.1" if ident == "llbot" else "1.0.0", "candidateCommit": "2" * 40 if ident == "llbot" else "1" * 40, "status": "available" if ident == "llbot" else "current"} for ident in manage.ORDER]
        report = {"schemaVersion": 1, "lastAttempt": {"status": "ok"}, "lastSuccess": {"baseCommit": base, "components": rows}}
        return repo, policy, lock, report

    def test_isolated_candidate_and_checksums_with_real_git(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo, policy, lock, report = self.fixture(root)
            # Windows normally ignores the filesystem executable bit. The
            # imported Git tree still has to retain upstream file modes.
            git(repo, "config", "core.filemode", "false")
            git(repo, "config", "core.symlinks", "false")
            before = git(repo, "rev-parse", "HEAD").stdout
            old = tree(**{"file.txt": "baseline\n"})
            incoming = {**old, **tree(**{"upstream.txt": "new\n", "bin/source-helper.mjs": "tracked upstream code\n"}),
                        "guide": ("120000", b"file.txt"), "run.sh": ("100755", b"#!/bin/sh\nexit 0\n")}
            proof = {"sourceCommit": "2" * 40, "upstreamTreeSha256": tree_digest(incoming)}
            with patch.object(manage, "snapshot", side_effect=[(old, {}), (incoming, proof)] + [(old, {"sourceCommit": "1" * 40})] * 5), patch.object(manage, "check_compatibility"), patch.object(manage, "rebuild_component_lock", return_value={"version": "1.0.1", "sourceCommit": "2" * 40}), patch.object(manage, "check", return_value=copy.deepcopy(report)):
                result = manage.prepare(repo, FixtureClient(), policy, lock, report, root / "candidate", "automation/upstream-fixture")
            self.assertEqual(result["stage"]["status"], "ready")
            self.assertEqual(git(repo, "rev-parse", "HEAD").stdout, before)
            self.assertEqual(git(repo, "status", "--porcelain").stdout, b"")
            candidate = root / "candidate"
            self.assertTrue((candidate / "vendor/llbot-core/upstream.txt").exists())
            self.assertIn(b"120000", git(candidate, "ls-files", "--stage", "vendor/llbot-core/guide").stdout)
            self.assertIn(b"100755", git(candidate, "ls-files", "--stage", "vendor/llbot-core/run.sh").stdout)
            self.assertTrue(git(candidate, "ls-files", "vendor/llbot-core/bin/source-helper.mjs").stdout)
            self.assertEqual(json.loads((candidate / "deploy/components.lock.json").read_text())["components"]["llbot"]["version"], "1.0.1")
            verification = subprocess.run([sys.executable, "tools/file-checksums.py"], cwd=candidate, capture_output=True)
            self.assertEqual(verification.returncode, 0, verification.stderr.decode())

    def test_git_attribute_byte_rewrite_blocks_and_removes_only_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo, policy, lock, report = self.fixture(root)
            old = tree(**{"file.txt": "baseline\n"})
            incoming = {**old, ".gitattributes": ("100644", b"*.txt text eol=lf\n"),
                        "upstream.txt": ("100644", b"exact upstream bytes\r\n")}
            proof = {"sourceCommit": "2" * 40, "upstreamTreeSha256": tree_digest(incoming)}
            with patch.object(manage, "snapshot", side_effect=[(old, {}), (incoming, proof)] + [(old, {"sourceCommit": "1" * 40})] * 5), patch.object(manage, "check_compatibility"), patch.object(manage, "rebuild_component_lock", return_value={"version": "1.0.1", "sourceCommit": "2" * 40}), patch.object(manage, "check", return_value=copy.deepcopy(report)):
                with self.assertRaisesRegex(Blocked, "Git attributes changed"):
                    manage.prepare(repo, FixtureClient(), policy, lock, report, root / "candidate", "automation/upstream-attributes")
            self.assertFalse((root / "candidate").exists())
            self.assertEqual(git(repo, "status", "--porcelain").stdout, b"")
            self.assertNotEqual(git(repo, "show-ref", "--verify", "refs/heads/automation/upstream-attributes", check=False).returncode, 0)

    def test_git_checkout_byte_rewrite_blocks_even_when_the_index_is_exact(self):
        for attributes, filename in ((b"*.bat text eol=crlf\n", "upstream.bat"),
                                     (b"*.txt text=auto\n", "upstream.txt")):
            with self.subTest(attributes=attributes), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                repo, policy, lock, report = self.fixture(root)
                before = git(repo, "rev-parse", "HEAD").stdout
                old = tree(**{"file.txt": "baseline\n"})
                incoming = {**old, ".gitattributes": ("100644", attributes),
                            filename: ("100644", b"exact upstream LF bytes\n")}
                proof = {"sourceCommit": "2" * 40, "upstreamTreeSha256": tree_digest(incoming)}
                with patch.object(manage, "snapshot", side_effect=[(old, {}), (incoming, proof)] + [(old, {"sourceCommit": "1" * 40})] * 5), patch.object(manage, "check_compatibility"), patch.object(manage, "rebuild_component_lock", return_value={"version": "1.0.1", "sourceCommit": "2" * 40}), patch.object(manage, "check", return_value=copy.deepcopy(report)):
                    with self.assertRaisesRegex(Blocked, "Git checkout changed verified source bytes"):
                        manage.prepare(repo, FixtureClient(), policy, lock, report, root / "candidate", "automation/upstream-checkout")
                self.assertFalse((root / "candidate").exists())
                self.assertEqual(git(repo, "rev-parse", "HEAD").stdout, before)
                self.assertEqual(git(repo, "status", "--porcelain").stdout, b"")
                self.assertNotEqual(git(repo, "show-ref", "--verify", "refs/heads/automation/upstream-checkout", check=False).returncode, 0)

    def test_conflict_before_candidate_creation_and_no_source_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo, policy, lock, report = self.fixture(root)
            old = tree(**{"file.txt": "upstream original\n"})
            incoming = tree(**{"file.txt": "upstream changed\n"})
            with patch.object(manage, "snapshot", side_effect=[(old, {}), (incoming, {})]), patch.object(manage, "check_compatibility"):
                with self.assertRaises(Blocked):
                    manage.prepare(repo, FixtureClient(), policy, lock, report, root / "candidate", "automation/upstream-conflict")
            self.assertFalse((root / "candidate").exists())
            self.assertEqual(git(repo, "status", "--porcelain").stdout, b"")
            self.assertNotEqual(git(repo, "show-ref", "--verify", "refs/heads/automation/upstream-conflict", check=False).returncode, 0)

    def test_uncommitted_vendor_patch_never_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo, policy, lock, report = self.fixture(root)
            (repo / "vendor/llbot-core/file.txt").write_text("uncommitted local integration")
            with self.assertRaisesRegex(Blocked, "uncommitted"):
                manage.prepare(repo, FixtureClient(), policy, lock, report, root / "candidate", "automation/upstream-uncommitted")
            self.assertFalse((root / "candidate").exists())

    def test_failed_check_preserves_last_success_and_redacts_raw_exception(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report_path = root / "report.json"
            report_path.write_bytes(json_bytes({"schemaVersion": 1, "lastSuccess": {"checkedAt": "before", "components": []}}))
            with patch.object(manage, "load_configuration", side_effect=ValueError("secret fixture token")):
                code = manage.main(["check", "--repo", str(root), "--report", str(report_path)])
            result = json.loads(report_path.read_text())
            self.assertEqual(code, 1)
            self.assertEqual(result["lastSuccess"]["checkedAt"], "before")
            self.assertEqual(result["lastAttempt"]["status"], "failed")
            self.assertNotIn("secret fixture token", report_path.read_text())


if __name__ == "__main__":
    unittest.main()
