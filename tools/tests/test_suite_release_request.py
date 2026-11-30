"""Real Git history/artifact checks and a recording no-network GitHub boundary."""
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
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import release_request as release


class FixtureApi:
    def __init__(self, main, hashes=None):
        self.main, self.tag, self.release, self.draft = main, None, None, False
        self.calls, self.hashes, self.fail_create = [], hashes or {}, False

    def request(self, method, path, body=None, *, missing=False):
        self.calls.append((method, path, body))
        if method == "POST" and path == "/git/refs":
            if self.fail_create:
                raise release.ReleaseError("Fixture rejected an unacknowledged tag write")
            self.tag = {"ref": body["ref"], "object": {"type": "commit", "sha": body["sha"]}}
            return self.tag
        if method != "GET":
            raise AssertionError("Only one new tag creation is an allowed helper write")
        if path == "/git/ref/heads/main":
            return {"object": {"sha": self.main}}
        if path.startswith("/git/ref/tags/"):
            return self.tag
        if path.startswith("/releases/tags/"):
            return self.release
        if path.startswith("/releases?"):
            if self.draft:
                return [{"tag_name": self.draft, "draft": True}]
            return []
        raise AssertionError(path)

    def create_release(self, argv, **kwargs):
        tag = argv[3]
        self.release = {"tag_name": tag, "draft": False, "prerelease": False,
                        "assets": [{"name": name, "state": "uploaded", **item} for name, item in self.hashes.items()]}
        self.calls.append(("CLI", argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, "fixture", "")


class ReleaseRequestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.root = self.directory / "repository"
        self.root.mkdir()
        self.git("init", "--quiet", "--initial-branch=main")
        self.git("config", "core.autocrlf", "false")
        spec = importlib.util.spec_from_file_location("fixture_release_verifier", ROOT / "tools/suite/release_package.py")
        self.verifier = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.verifier)
        names = self.verifier.REQUIRED | {".github/workflows/release-package.yml"}
        for name in names | {f"vendor/{vendor}/source.txt" for vendor in self.verifier.VENDORS}:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"exact reviewed source fixture\n")
        shutil.copyfile(ROOT / "tools/suite/release_package.py", self.root / "tools/suite/release_package.py")
        self.git("add", ".")
        paths = self.git("ls-files").splitlines()
        (self.root / "SHA256SUMS.txt").write_text("".join(hashlib.sha256((self.root / name).read_bytes()).hexdigest() + "  " + name + "\n" for name in paths), "utf-8")
        self.source = self.save("Reviewed source")
        self.tag = "q-pet-suite-2026.11.30-" + self.source[:12]
        self.request = {"schemaVersion": 1, "tag": self.tag, "sourceCommit": self.source}
        path = self.root / release.REQUEST_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.request), "utf-8")
        self.head = self.save("Request the reviewed release")
        self.git("update-ref", "refs/remotes/origin/main", self.head)
        self.event = {"repository": {"full_name": release.REPOSITORY}, "ref": "refs/heads/main", "before": self.source, "after": self.head, "deleted": False}
        self.context = {"repository": release.REPOSITORY, "event_name": "push", "ref": "refs/heads/main", "sha": self.head}
        self.selection = release.plan(self.root, self.event, self.context)

    def git(self, *args):
        result = subprocess.run(["git", "-C", str(self.root), "-c", "core.hooksPath=" + __import__("os").devnull, *args],
            capture_output=True, text=True, encoding="utf-8", check=True)
        return result.stdout.strip()

    def save(self, message):
        self.git("add", ".")
        self.git("-c", "user.name=Release fixture", "-c", "user.email=release@example.invalid", "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", message)
        return self.git("rev-parse", "HEAD")

    def artifacts(self, *, forge_source=False):
        directory = self.directory / "artifacts"
        directory.mkdir()
        base = "Q-PET-Suite-" + self.tag + "-Windows-x64"
        archive = directory / (base + ".zip")
        public = {}
        index = {}
        for row in self.git("ls-tree", "-r", self.source).splitlines():
            metadata, name = row.split("\t", 1)
            mode, kind, blob = metadata.split()
            public[name] = subprocess.check_output(["git", "-C", str(self.root), "show", self.source + ":" + name])
            index[name] = {"mode": mode, "blob": blob}
        if forge_source:
            public["Install-QPetSuite.cmd"] = b"different source with a forged commit stamp"
            public["SHA256SUMS.txt"] = "".join(hashlib.sha256(value).hexdigest() + "  " + name + "\n" for name, value in sorted(public.items()) if name != "SHA256SUMS.txt").encode()
            index = {name: {"mode": item["mode"], "blob": hashlib.sha1(b"blob " + str(len(public[name])).encode() + b"\0" + public[name]).hexdigest()} for name, item in index.items()}
        metadata = {"schemaVersion": 1, "version": self.tag, "commit": self.source, "sourceMode": "Vendor", "target": "Windows x64"}
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as package:
            for name, content in public.items():
                package.writestr("Q-PET-Suite/" + name, content)
            package.writestr("Q-PET-Suite/RELEASE-MANIFEST.json", json.dumps(metadata))
            package.writestr("Q-PET-Suite/START-HERE.txt", "Fixture release instructions")
            if "RELEASE-GIT-INDEX.json" in self.verifier.GENERATED:
                package.writestr("Q-PET-Suite/RELEASE-GIT-INDEX.json", json.dumps({"schemaVersion": 1, "commit": self.source, "files": index}))
        (directory / (base + ".manifest.json")).write_text(json.dumps(metadata), "utf-8")
        (directory / (base + ".sha256")).write_text(hashlib.sha256(archive.read_bytes()).hexdigest() + "  " + archive.name + "\n", "utf-8")
        (directory / (base + "-RELEASE-NOTES.md")).write_text("# Reviewed release\n", "utf-8")
        return directory

    def without_network(self, api, directory):
        original = release.git
        def local_git(root, *args, **kwargs):
            if args[0] == "fetch":
                self.assertEqual(args, ("fetch", "--no-tags", "https://github.com/" + release.REPOSITORY + ".git", api.main))
                return subprocess.CompletedProcess(args, 0, b"", b"")
            return original(root, *args, **kwargs)
        with patch.object(release, "git", side_effect=local_git):
            return release.publish(self.root, directory, self.selection, api, api.create_release)

    def test_main_request_selects_the_explicit_ancestor_not_the_request_head(self):
        self.assertEqual(self.selection["mode"], "request")
        self.assertEqual(self.selection["source_commit"], self.source)
        self.assertEqual(self.selection["control_commit"], self.head)
        self.assertNotEqual(self.source, self.head)
        self.assertEqual(self.selection["version"], self.tag)

    def test_request_schema_rejects_commands_urls_wrong_versions_duplicates_and_short_shas(self):
        variants = [{**self.request, "repository": "other/target"}, {**self.request, "command": "gh release delete"},
                    {**self.request, "url": "https://example.invalid"}, {**self.request, "sourceCommit": "main"},
                    {**self.request, "tag": "q-pet-suite-2026.99.30-" + self.source[:12]}, {**self.request, "schemaVersion": True},
                    {**self.request, "tag": self.tag + "\nINJECT=value"}]
        for value in variants:
            with self.subTest(value=value), self.assertRaises(release.ReleaseError):
                release.parse_request(json.dumps(value).encode())
        with self.assertRaises(release.ReleaseError):
            release.parse_request(b'{"schemaVersion":1,"schemaVersion":1}')

    def test_main_changes_without_a_request_and_other_repositories_cannot_publish(self):
        (self.root / "another.txt").write_text("unrelated change")
        newest = self.save("Unrelated main change")
        self.git("update-ref", "refs/remotes/origin/main", newest)
        with self.assertRaisesRegex(release.ReleaseError, "did not change"):
            release.plan(self.root, {**self.event, "before": self.head, "after": newest}, {**self.context, "sha": newest})
        with self.assertRaisesRegex(release.ReleaseError, "restricted"):
            release.plan(self.root, self.event, {**self.context, "repository": "other/repo"})

    def test_changed_request_and_different_workflows_fail_before_publication(self):
        changed = {**self.request, "tag": self.tag + ".2"}
        (self.root / release.REQUEST_PATH).write_text(json.dumps(changed))
        newest = self.save("Replace the request")
        with self.assertRaisesRegex(release.ReleaseError, "changed while"):
            release.validate_request_at(self.root, self.head, newest)
        (self.root / ".github/workflows/release-package.yml").write_text("a new workflow")
        changed_workflow = self.save("Change workflow")
        with self.assertRaisesRegex(release.ReleaseError, "identical workflow"):
            release.validate_request_at(self.root, newest, changed_workflow)

    def test_source_from_an_unmerged_branch_is_rejected(self):
        self.git("checkout", "--quiet", "-b", "unmerged", self.source)
        (self.root / "unmerged.txt").write_text("unreviewed")
        orphan = self.save("Unmerged code")
        self.git("checkout", "--quiet", "main")
        request = {"schemaVersion": 1, "tag": "q-pet-suite-2026.11.30-" + orphan[:12], "sourceCommit": orphan}
        (self.root / release.REQUEST_PATH).write_text(json.dumps(request))
        head = self.save("Invalid release request")
        self.git("update-ref", "refs/remotes/origin/main", head)
        with self.assertRaisesRegex(release.ReleaseError, "not an ancestor"):
            release.validate_request_at(self.root, head, head)

    def test_pr_and_dispatch_remain_verification_only_and_legacy_tags_keep_their_source(self):
        for name in ("pull_request", "workflow_dispatch"):
            value = release.plan(self.root, self.event, {**self.context, "event_name": name})
            self.assertEqual(value["mode"], "verify")
            self.assertEqual(value["source_commit"], self.head)
        self.git("tag", "q-pet-suite-legacy", self.head)
        value = release.plan(self.root, {**self.event, "ref": "refs/tags/q-pet-suite-legacy"}, {**self.context, "ref": "refs/tags/q-pet-suite-legacy"})
        self.assertEqual(value["mode"], "tag")
        self.assertEqual(value["source_commit"], self.head)
        with self.assertRaisesRegex(release.ReleaseError, "does not match"):
            release.plan(self.root, self.event, {**self.context, "ref": "refs/tags/q-pet-suite-legacy"})

    def test_publish_creates_only_one_exact_tag_and_new_verified_release(self):
        directory = self.artifacts()
        _, _, hashes = release.assets_at(self.root, directory, self.source, self.tag)
        api = FixtureApi(self.head, hashes)
        result = self.without_network(api, directory)
        self.assertTrue(result["published"])
        writes = [call for call in api.calls if call[0] == "POST"]
        self.assertEqual(writes, [("POST", "/git/refs", {"ref": "refs/tags/" + self.tag, "sha": self.source})])
        commands = [call for call in api.calls if call[0] == "CLI"]
        self.assertEqual(len(commands), 1)
        argv = commands[0][1]
        self.assertIn("--verify-tag", argv)
        self.assertNotIn("--clobber", argv)
        self.assertNotIn("--target", argv)
        self.assertEqual(result["sourceCommit"], self.source)

    def test_existing_tag_release_or_draft_never_gets_any_write(self):
        for kind in ("tag", "release", "draft"):
            with self.subTest(kind=kind):
                api = FixtureApi(self.head)
                if kind == "tag":
                    api.tag = {"object": {"type": "commit", "sha": self.source}}
                elif kind == "release":
                    api.release = {"tag_name": self.tag}
                else:
                    api.draft = self.tag
                with self.assertRaises(release.ReleaseError):
                    release.require_unused(api, self.tag, self.source, True)
                self.assertFalse(any(call[0] != "GET" for call in api.calls))

    def test_rehashed_archive_with_a_forged_commit_stamp_never_reaches_github(self):
        api = FixtureApi(self.head)
        with self.assertRaisesRegex(release.ReleaseError, "differ.*Git commit"):
            self.without_network(api, self.artifacts(forge_source=True))
        self.assertEqual(api.calls, [])

    def test_manifest_sidecar_cannot_publish_different_metadata_from_the_zip(self):
        directory = self.artifacts()
        sidecar = next(directory.glob("*.manifest.json"))
        sidecar.write_text(json.dumps({**json.loads(sidecar.read_text()), "extra": "different version information"}), "utf-8")
        api = FixtureApi(self.head)
        with self.assertRaisesRegex(release.ReleaseError, "sidecar differs"):
            self.without_network(api, directory)
        self.assertEqual(api.calls, [])

    def test_main_moving_during_final_checks_creates_no_tag_or_release(self):
        api = FixtureApi(self.head)
        original = api.request
        main_reads = 0
        def move_main(method, path, body=None, **kwargs):
            nonlocal main_reads
            if path == "/git/ref/heads/main":
                main_reads += 1
                if main_reads == 2:
                    api.main = "a" * 40
            return original(method, path, body, **kwargs)
        with patch.object(api, "request", side_effect=move_main), self.assertRaisesRegex(release.ReleaseError, "Main changed"):
            self.without_network(api, self.artifacts())
        self.assertFalse(any(call[0] != "GET" for call in api.calls))

    def test_ambiguous_tag_creation_is_not_retried_or_published(self):
        api = FixtureApi(self.head)
        api.fail_create = True
        with self.assertRaisesRegex(release.ReleaseError, "unacknowledged"):
            self.without_network(api, self.artifacts())
        self.assertEqual(sum(call[0] == "POST" for call in api.calls), 1)
        self.assertFalse(any(call[0] == "CLI" for call in api.calls))

    def test_write_token_client_will_not_follow_redirects(self):
        self.assertIsNone(release.NoRedirect().redirect_request(None, None, 302, "", {}, "https://outside.invalid"))


if __name__ == "__main__":
    unittest.main()
