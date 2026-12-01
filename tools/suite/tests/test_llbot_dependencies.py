"""Dependency drift must fail before source execution or cache reuse."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from llbot_dependency_fixture import dependency_fixture, digest, FE, MANAGERS, RECORD
from python_dependency_fixture import copy_python_dependencies

SPEC = importlib.util.spec_from_file_location("dependency_source_build", REPO / "tools/suite/source_build.py")
source_build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(source_build)


def dependency_helper():
    path = REPO / "tools/suite/llbot_dependencies.py"
    spec = importlib.util.spec_from_file_location("dependency_contract", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build_fixture(repo: Path) -> dict:
    record = dependency_fixture(repo)
    for directory in source_build.SOURCES.values():
        root = repo / "vendor" / directory
        root.mkdir(parents=True, exist_ok=True)
        (root / "source.txt").write_text("vendored source\n", "utf-8")
    provider = repo / "vendor/maibot/dashboard/src/routes/config/providerTemplates.ts"
    provider.parent.mkdir(parents=True)
    provider.write_text("export const PROVIDER_TEMPLATES = [\n  {\n    id: 'mai_replier',\n"
                        "    defaultApiKey: '',\n    name: 'fixture',\n  },\n];\n")
    redaction = repo / source_build.REDACTION_RECORD
    redaction.parent.mkdir(parents=True, exist_ok=True)
    redaction.write_bytes((REPO / source_build.REDACTION_RECORD).read_bytes())
    lock = repo / "deploy/components.lock.json"
    lock.parent.mkdir(parents=True)
    lock.write_text(json.dumps({"bootstrap": {}, "components": {
        component: {"version": "1.0.0", "sourceCommit": "1" * 40} for component in source_build.SOURCES}}))
    for name in ("tools/Build-QPetSources.ps1", "tools/suite/QPetSourceBuild.psm1",
                 "tools/suite/source_build.py", "tools/suite/llbot_dependencies.py",
                 "tools/suite/check_llbot_modules.mjs", "tools/source_redactions.py"):
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture validator input\n")
    copy_python_dependencies(repo)
    return record


class LLBotDependencyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.repo = Path(self.temporary.name) / "repo"
        self.record = dependency_fixture(self.repo)
        self.helper = dependency_helper()
        self.destination = Path(self.temporary.name) / "sources"

    def copy_sources(self):
        shutil.copytree(self.repo / "vendor", self.destination)

    def update_record(self):
        (self.repo / RECORD).write_text(json.dumps(self.record), "utf-8")

    def test_plan_binds_every_reviewed_input_and_both_locks(self):
        proof = self.helper.plan(self.repo)
        self.assertEqual(set(proof), {"fingerprint", "managers", "inputs", "overlays"})
        self.assertEqual(proof["managers"], MANAGERS)
        self.assertEqual(proof["inputs"], self.record["inputs"])
        self.assertEqual(proof["overlays"], self.record["overlays"])
        self.assertEqual(len(proof["fingerprint"]), 64)
        self.assertEqual(self.helper.plan(self.repo), proof)

    def test_every_changed_or_missing_dependency_input_blocks(self):
        for name in self.record["inputs"]:
            with self.subTest(name=name):
                path = self.repo / name
                payload = path.read_bytes()
                path.write_bytes(payload + b"\n")
                with self.assertRaises(ValueError): self.helper.plan(self.repo)
                path.unlink()
                with self.assertRaises(ValueError): self.helper.plan(self.repo)
                path.write_bytes(payload)

    def test_unreviewed_workspace_and_workspace_pattern_block(self):
        extra = self.repo / "vendor/llbot-core/packages/new-plugin/package.json"
        extra.parent.mkdir(parents=True)
        extra.write_text('{"name":"unreviewed"}')
        with self.assertRaisesRegex(ValueError, "workspace|input"):
            self.helper.plan(self.repo)
        shutil.rmtree(extra.parent)
        path = self.repo / "vendor/llbot-core/package.json"
        value = json.loads(path.read_text())
        value["workspaces"].append("src/*")
        path.write_text(json.dumps(value))
        self.record["inputs"][path.relative_to(self.repo).as_posix()] = digest(path.read_bytes())
        self.update_record()
        with self.assertRaisesRegex(ValueError, "workspace"):
            self.helper.plan(self.repo)

    def test_competing_locks_and_package_manager_configuration_block(self):
        unexpected = [
            "vendor/llbot-core/package-lock.json", "vendor/llbot-core/npm-shrinkwrap.json",
            "vendor/llbot-core/.npmrc", "vendor/llbot-core/.yarnrc",
            "vendor/llbot-core/packages/plugin-sdk/.npmrc", "vendor/llbot-core/packages/.yarnrc.yml",
            f"{FE}/package-lock.json", f"{FE}/npm-shrinkwrap.json", f"{FE}/yarn.lock",
            f"{FE}/pnpm-lock.yaml", f"{FE}/.npmrc", f"{FE}/.yarnrc.yml",
            "vendor/llbot-core/src/plugin/internal/service/webui/.npmrc",
            "vendor/llbot-ntqq/npm-shrinkwrap.json", "vendor/llbot-onebot11/.npmrc",
            "vendor/llbot-core/.yarn/plugins/unchecked.cjs",
        ]
        for name in unexpected:
            with self.subTest(name=name):
                path = self.repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("unreviewed")
                with self.assertRaises(ValueError): self.helper.plan(self.repo)
                path.unlink()

    def test_yarn_environment_files_in_vendor_install_ancestry_block(self):
        directories = ["vendor/llbot-core", "vendor/llbot-core/packages",
                       "vendor/llbot-core/src/plugin/internal/service/webui", FE]
        for directory in directories:
            with self.subTest(directory=directory):
                path = self.repo / directory / ".env.yarn"
                path.write_text("NODE_OPTIONS=--require=unreviewed-loader.cjs\n", "utf-8")
                try:
                    with self.assertRaisesRegex(ValueError, "configuration"):
                        self.helper.plan(self.repo)
                finally:
                    path.unlink()

    def test_yarn_environment_files_in_staging_root_and_install_ancestry_block(self):
        self.copy_sources()
        self.helper.stage(self.repo, self.destination)
        directories = [".", "llbot-core", "llbot-core/packages",
                       "llbot-core/src/plugin/internal/service/webui", FE.removeprefix("vendor/")]
        for directory in directories:
            with self.subTest(directory=directory):
                path = self.destination / directory / ".env.yarn"
                path.write_text("ESBUILD_BINARY_PATH=unreviewed-binary\n", "utf-8")
                try:
                    for operation in (self.helper.stage, self.helper.verify):
                        with self.subTest(operation=operation.__name__):
                            with self.assertRaisesRegex(ValueError, "configuration"):
                                operation(self.repo, self.destination)
                finally:
                    path.unlink()

    def test_overlay_tampering_blocks_before_any_staged_lock_is_replaced(self):
        self.copy_sources()
        original = (self.destination / "llbot-core/yarn.lock").read_bytes()
        overlay = self.repo / "patches/llbot/dependencies/webui.package-lock.json"
        overlay.write_bytes(overlay.read_bytes() + b"\n")
        with self.assertRaises(ValueError): self.helper.stage(self.repo, self.destination)
        self.assertEqual((self.destination / "llbot-core/yarn.lock").read_bytes(), original)
        self.assertFalse((self.destination / FE.removeprefix("vendor/") / "package-lock.json").exists())

    def test_stage_overlays_only_reviewed_locks_and_preserves_vendor_bytes(self):
        self.copy_sources()
        before = {name: (self.repo / name).read_bytes() for name in self.record["inputs"]}
        proof = self.helper.stage(self.repo, self.destination)
        self.assertEqual(proof, self.helper.plan(self.repo))
        self.assertEqual(proof, self.helper.verify(self.repo, self.destination))
        for name, payload in before.items():
            self.assertEqual((self.repo / name).read_bytes(), payload)
        for name, target in {"yarn.lock": "llbot-core/yarn.lock",
                             "webui.package-lock.json": FE.removeprefix("vendor/") + "/package-lock.json"}.items():
            self.assertEqual((self.destination / target).read_bytes(),
                             (self.repo / "patches/llbot/dependencies" / name).read_bytes())

    def test_stage_does_not_modify_vendor_through_a_hardlinked_copy(self):
        self.copy_sources()
        source = self.repo / "vendor/llbot-core/yarn.lock"
        original = source.read_bytes()
        target = self.destination / "llbot-core/yarn.lock"
        target.unlink()
        try: os.link(source, target)
        except OSError: self.skipTest("Hard links are unavailable on this filesystem")
        self.helper.stage(self.repo, self.destination)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(self.helper.verify(self.repo, self.destination), self.helper.plan(self.repo))

    def test_stage_checks_every_manifest_before_writing_either_overlay(self):
        self.copy_sources()
        original = (self.destination / "llbot-core/yarn.lock").read_bytes()
        target = self.destination / "llbot-onebot11/package-lock.json"
        target.write_bytes(target.read_bytes() + b"\n")
        with self.assertRaises(ValueError): self.helper.stage(self.repo, self.destination)
        self.assertEqual((self.destination / "llbot-core/yarn.lock").read_bytes(), original)
        self.assertFalse((self.destination / FE.removeprefix("vendor/") / "package-lock.json").exists())

    def test_verify_rejects_changed_manifests_and_each_overlaid_lock(self):
        self.copy_sources()
        self.helper.stage(self.repo, self.destination)
        paths = [name.removeprefix("vendor/") for name in self.record["inputs"]]
        paths.append(FE.removeprefix("vendor/") + "/package-lock.json")
        for name in paths:
            with self.subTest(name=name):
                path = self.destination / name
                payload = path.read_bytes()
                path.write_bytes(payload + b"\n")
                with self.assertRaises(ValueError): self.helper.verify(self.repo, self.destination)
                path.write_bytes(payload)

    def test_verify_accepts_yarn_generated_state_but_not_new_config_or_workspace(self):
        self.copy_sources()
        self.helper.stage(self.repo, self.destination)
        state = self.destination / "llbot-core/.yarn/install-state.gz"
        state.parent.mkdir(parents=True)
        state.write_bytes(b"generated install state")
        self.assertEqual(self.helper.verify(self.repo, self.destination), self.helper.plan(self.repo))
        for relative in ("llbot-core/.yarn/releases/unchecked.cjs", "llbot-core/.npmrc",
                         "llbot-core/packages/new-plugin/package.json"):
            path = self.destination / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("unreviewed")
            with self.assertRaises(ValueError): self.helper.verify(self.repo, self.destination)
            path.unlink()

    def test_staging_root_cannot_supply_an_unreviewed_package_manager_config(self):
        self.copy_sources()
        (self.destination / ".yarnrc.yml").write_text("yarnPath: unreviewed-yarn.cjs\n")
        original = (self.destination / "llbot-core/yarn.lock").read_bytes()
        with self.assertRaises(ValueError): self.helper.stage(self.repo, self.destination)
        self.assertEqual((self.destination / "llbot-core/yarn.lock").read_bytes(), original)

    def test_missing_or_invalid_receipt_is_rejected(self):
        path = self.repo / RECORD
        payload = path.read_bytes()
        for record in ({**self.record, "schemaVersion": 2},
                       {**self.record, "inputs": {**self.record["inputs"], "../escape": "0" * 64}},
                       {**self.record, "overlays": {"yarn.lock": "0" * 64}},
                       {**self.record, "managers": {**MANAGERS, "npm": "latest"}}):
            with self.subTest(record=record.keys()):
                path.write_text(json.dumps(record))
                with self.assertRaises(ValueError): self.helper.plan(self.repo)
        path.unlink()
        with self.assertRaises(ValueError): self.helper.plan(self.repo)
        path.write_bytes(payload)

    def test_source_and_destination_links_are_rejected_before_writes(self):
        self.copy_sources()
        target = self.repo / "vendor/llbot-core/package.json"
        outside = Path(self.temporary.name) / "external-package.json"
        outside.write_bytes(target.read_bytes())
        target.unlink()
        try: target.symlink_to(outside)
        except OSError: self.skipTest("Creating symlinks requires privileges on this Windows runner")
        with self.assertRaises(ValueError): self.helper.plan(self.repo)
        target.unlink()
        target.write_bytes(outside.read_bytes())
        linked = self.destination / "llbot-core/src/plugin/internal/service/webui/FE"
        moved = Path(self.temporary.name) / "external-webui"
        linked.rename(moved)
        linked.symlink_to(moved, target_is_directory=True)
        with self.assertRaises(ValueError): self.helper.stage(self.repo, self.destination)
        self.assertFalse((moved / "package-lock.json").exists())

    def test_stage_cannot_overlay_vendor_in_place(self):
        before = (self.repo / "vendor/llbot-core/yarn.lock").read_bytes()
        with self.assertRaises(ValueError): self.helper.stage(self.repo, self.repo / "vendor")
        self.assertEqual((self.repo / "vendor/llbot-core/yarn.lock").read_bytes(), before)

    def test_cli_returns_the_same_proof_for_plan_stage_and_verify(self):
        self.copy_sources()
        helper = REPO / "tools/suite/llbot_dependencies.py"
        proof = self.helper.plan(self.repo)
        for operation in ("plan", "stage", "verify"):
            command = [sys.executable, str(helper), operation, str(self.repo)]
            if operation != "plan": command.append(str(self.destination))
            completed = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertEqual(json.loads(completed.stdout), proof)


class SourceBuildDependencyContractTests(unittest.TestCase):
    def test_build_identity_binds_proof_validator_and_raw_receipt(self):
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            build_fixture(repo)
            initial = source_build.plan(repo)
            self.assertEqual(initial["llbotDependencies"], dependency_helper().plan(repo))
            for name in ("tools/suite/llbot_dependencies.py", "tools/suite/QPetSuite.psm1", RECORD):
                path = repo / name
                path.write_bytes(path.read_bytes() + b"\n")
                changed = source_build.plan(repo)
                self.assertNotEqual(initial["buildId"], changed["buildId"])
                initial = changed
            overlay = repo / "patches/llbot/dependencies/yarn.lock"
            overlay.write_bytes(overlay.read_bytes() + b"\n")
            record = json.loads((repo / RECORD).read_text())
            record["overlays"]["yarn.lock"] = digest(overlay.read_bytes())
            (repo / RECORD).write_text(json.dumps(record))
            self.assertNotEqual(initial["buildId"], source_build.plan(repo)["buildId"])

    def test_real_source_stager_applies_locks_and_blocks_bad_receipt_before_copy(self):
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary) / "repo"
            build_fixture(repo)
            destination = Path(temporary) / "sources"
            source_build.stage(repo, destination)
            self.assertEqual(dependency_helper().verify(repo, destination), dependency_helper().plan(repo))
            (repo / "patches/llbot/dependencies/yarn.lock").write_text("unreviewed")
            rejected = Path(temporary) / "rejected"
            with self.assertRaises(ValueError): source_build.stage(repo, rejected)
            self.assertFalse(rejected.exists())

    def test_strict_cache_rejects_extra_dependency_while_default_keeps_private_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            artifacts = root / "artifacts"
            artifacts.mkdir()
            (artifacts / "llbot.js").write_text("built locally")
            manifest = root / "hashes.json"
            source_build.artifact_manifest(artifacts, manifest)
            source_build.verify_artifacts(artifacts, manifest, strict=True)
            extra = artifacts / "node_modules/unreviewed/package.json"
            extra.parent.mkdir(parents=True)
            extra.write_text('{"name":"unreviewed"}')
            source_build.verify_artifacts(artifacts, manifest)
            with self.assertRaisesRegex(ValueError, "unexpected|Unexpected|set|extra"):
                source_build.verify_artifacts(artifacts, manifest, strict=True)
            command = [sys.executable, str(REPO / "tools/suite/source_build.py"),
                       "verify", str(artifacts), str(manifest), "--strict"]
            self.assertNotEqual(subprocess.run(command, capture_output=True, check=False).returncode, 0)

    def test_strict_cache_rejects_internal_file_and_directory_symlinks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            artifacts = root / "artifacts"
            artifacts.mkdir()
            (artifacts / "llbot.js").write_text("built locally")
            manifest = root / "hashes.json"
            source_build.artifact_manifest(artifacts, manifest)
            linked = artifacts / "shadow.js"
            try: linked.symlink_to(artifacts / "llbot.js")
            except OSError: self.skipTest("Creating symlinks requires privileges on this Windows runner")
            with self.assertRaisesRegex(ValueError, "link"):
                source_build.verify_artifacts(artifacts, manifest, strict=True)
            linked.unlink()
            directory = artifacts / "private"
            directory.mkdir()
            linked.symlink_to(directory, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "link"):
                source_build.verify_artifacts(artifacts, manifest, strict=True)


if __name__ == "__main__":
    unittest.main()
