"""No production credential defaults may enter a built source candidate."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from llbot_dependency_fixture import dependency_fixture
from python_dependency_fixture import copy_python_dependencies
sys.path.insert(0, str(REPO / "tools"))
SPEC = importlib.util.spec_from_file_location("qpet_redaction_source_build", REPO / "tools/suite/source_build.py")
source_build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(source_build)
import source_redactions as redactions
sys.path.insert(0, str(REPO / "tools/upstream"))
import manage
from upstream_lib import Blocked
TARGET = "dashboard/src/routes/config/providerTemplates.ts"


class SourceRedactionTests(unittest.TestCase):
    def repository(self, root, value="SYNTHETIC-TEST-CREDENTIAL-ONLY"):
        for directory in source_build.SOURCES.values():
            path = root / "vendor" / directory
            path.mkdir(parents=True)
            (path / "file.txt").write_text("source fixture\n")
        target = root / "vendor/maibot" / TARGET
        target.parent.mkdir(parents=True)
        target.write_text("export const PROVIDER_TEMPLATES = [\n  {\n    id: 'mai_replier',\n"
                          "    defaultApiKey: '" + value + "',\n    name: 'fixture',\n  },\n]\n")
        record = root / redactions.RECORD
        record.parent.mkdir(parents=True)
        record.write_bytes((REPO / redactions.RECORD).read_bytes())
        dependency_fixture(root)
        copy_python_dependencies(root)
        return target

    def build_inputs(self, root):
        lock = root / "deploy/components.lock.json"
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text(json.dumps({"bootstrap": {}, "components": {
            component: {"version": "1.0.0", "sourceCommit": "1" * 40}
            for component in source_build.SOURCES}}))
        for name in ("tools/Build-QPetSources.ps1", "tools/suite/QPetSourceBuild.psm1",
                     "tools/suite/source_build.py", "tools/suite/check_llbot_modules.mjs",
                     "tools/source_redactions.py", "tools/suite/llbot_dependencies.py"):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("source build fixture\n")
        copy_python_dependencies(root)

    def test_source_plan_refuses_a_reintroduced_default_without_mutating_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = self.repository(root)
            self.build_inputs(root)
            before = target.read_bytes()
            with self.assertRaisesRegex(ValueError, "redaction"):
                source_build.plan(root)
            self.assertEqual(target.read_bytes(), before)

    def test_build_identity_binds_both_redaction_rule_and_validator(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.repository(root, "")
            self.build_inputs(root)
            initial = source_build.plan(root)["buildId"]
            record = root / redactions.RECORD
            record.write_bytes(record.read_bytes() + b"\n")
            rule_changed = source_build.plan(root)["buildId"]
            self.assertNotEqual(initial, rule_changed)
            validator = root / "tools/source_redactions.py"
            validator.write_text("changed validator fixture\n")
            self.assertNotEqual(rule_changed, source_build.plan(root)["buildId"])

    def test_current_repository_does_not_contain_a_nonempty_provider_default(self):
        content = (REPO / "vendor/maibot" / TARGET).read_text()
        matches = list(re.finditer(r"defaultApiKey\s*:\s*(['\"])(.*?)\1", content))
        self.assertTrue(bool(matches), "The audited production provider field must remain reviewable")
        self.assertFalse(any(match.group(2) for match in matches),
                         "A production provider still contains a nonempty default credential; values are intentionally not displayed")

    def test_real_source_stager_refuses_reintroduced_default_before_copying(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.repository(root)
            destination = root / "build-stage"
            with self.assertRaises(ValueError):
                source_build.stage(root, destination)
            self.assertFalse(destination.exists())

    def test_replay_removes_only_the_selected_literal_and_stager_accepts_the_sanitized_tree(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = self.repository(root)
            original = target.read_bytes()
            sanitized, proof = redactions.redact_bytes(original)
            self.assertNotIn(b"SYNTHETIC-TEST-CREDENTIAL-ONLY", sanitized)
            self.assertEqual(sanitized, original.replace(b"SYNTHETIC-TEST-CREDENTIAL-ONLY", b""))
            self.assertNotIn("SYNTHETIC-TEST-CREDENTIAL-ONLY", json.dumps(proof))
            self.assertNotIn("SYNTHETIC-TEST-CREDENTIAL-ONLY", (root / redactions.RECORD).read_text())
            target.write_bytes(sanitized)
            self.assertEqual(redactions.redact_bytes(sanitized)[0], sanitized)
            destination = root / "stage"
            source_build.stage(root, destination)
            self.assertEqual((destination / "maibot" / TARGET).read_bytes(), sanitized)
            self.assertEqual(target.read_bytes(), sanitized, "Build verification must not mutate source or user configuration")

    def test_real_three_way_merge_replays_redaction_after_upstream_replaces_the_default(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = self.repository(root, "SYNTHETIC-UPSTREAM-ONE")
            original = target.read_bytes()
            sanitized, _ = redactions.redact_bytes(original)
            base = {TARGET: ("100644", original)}
            local = {TARGET: ("100644", sanitized), "qpet-local.py": ("100644", b"retained integration\n")}
            incoming = {TARGET: ("100644", original.replace(b"SYNTHETIC-UPSTREAM-ONE", b"SYNTHETIC-UPSTREAM-TWO")),
                        "new-upstream.py": ("100644", b"new upstream source\n")}
            merged, proof = manage.merge_component_sources(root, "maibot", base, local, incoming)
            self.assertEqual(merged[TARGET][1], sanitized)
            self.assertEqual(merged["qpet-local.py"], local["qpet-local.py"])
            self.assertEqual(merged["new-upstream.py"], incoming["new-upstream.py"])
            self.assertNotIn("SYNTHETIC-UPSTREAM", json.dumps(proof))
            redactions.verify_tree(root, merged)

    def test_ambiguous_or_changed_selector_blocks_with_a_fixed_value_free_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = self.repository(root)
            raw = target.read_bytes()
            for payload in (raw.replace(b"id: 'mai_replier'", b"id: 'renamed-provider'"),
                            raw + raw, raw.replace(b"defaultApiKey:", b"differentField:")):
                with self.assertRaises(ValueError) as error:
                    redactions.redact_bytes(payload)
                self.assertNotIn("SYNTHETIC-TEST-CREDENTIAL-ONLY", str(error.exception))
            with self.assertRaises(Blocked):
                manage.merge_component_sources(root, "maibot", {TARGET: ("100644", raw)},
                                               {TARGET: ("100644", raw)}, {TARGET: ("100644", raw)})

    def test_missing_or_linked_redaction_evidence_is_rejected_before_build(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.repository(root, "")
            record = root / redactions.RECORD
            record.unlink()
            with self.assertRaises(ValueError): source_build.stage(root, root / "missing")
            outside = root / "outside.json"
            outside.write_bytes((REPO / redactions.RECORD).read_bytes())
            try: record.symlink_to(outside)
            except OSError: self.skipTest("Creating symlinks requires privileges on this Windows runner")
            with self.assertRaises(ValueError): source_build.stage(root, root / "linked")
            self.assertFalse((root / "missing").exists())
            self.assertFalse((root / "linked").exists())


if __name__ == "__main__":
    unittest.main()
