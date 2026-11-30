"""Real program inventories and one-pointer activation/rollback, without processes."""
from __future__ import annotations

import hashlib
from pathlib import Path
import tempfile
import unittest

from tools.upstream.tests.test_local_update import FakeRuntime, install, local, write


def program(root: Path, home: Path, commit="b" * 40):
    base = root / "apps/qpet"
    host = root / "runtime/dotnet/10.0.100/dotnet.exe"
    write(host, b"private dotnet fixture")
    names = ("panel/QPet.Panel.dll", "panel/QPet.Panel.deps.json", "panel/QPet.Panel.runtimeconfig.json",
             "desktop/package.json", "desktop/main.cjs", "desktop/program-generation.cjs", "desktop/preload.cjs",
             "desktop/window-geometry.cjs", "desktop/node_modules/electron/dist/electron.exe")
    for name in names:
        write(base / name, ("program fixture: " + name).encode())
    write(base / "desktop/runtime.json", {"assembly": str(base / "panel/QPet.Panel.dll"), "dotnet": str(host),
        "qpetHome": str(home), "qpetProgramManifest": str(root / "state/qpet-program.json")})
    manifest = {"schemaVersion": 1, "sourceCommit": commit, "root": str(root), "qpetHome": str(home),
                "programRoot": str(base), "assembly": "panel/QPet.Panel.dll", "desktop": "desktop", "dotnet": str(host),
                "dotnetSha256": local.digest(host),
                "files": {path.relative_to(base).as_posix(): local.digest(path) for path in local.files(base)}}
    write(root / "state/qpet-program.json", manifest)
    return manifest


class ProgramTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="qpet-program-contract-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.anchor, self.home = self.directory / "suite", self.directory / "personal"
        install(self.anchor, self.home, self.directory / "repository")
        self.root = self.anchor / "updates" / ("a" * 32) / "suite"
        install(self.root, self.home, self.directory / "candidate-source", "new")
        self.manifest = program(self.root, self.home)

    def replace_runtime(self, **values):
        path = self.root / "apps/qpet/desktop/runtime.json"
        runtime = local.read(path)
        runtime.update(values)
        write(path, runtime)
        self.manifest["files"]["desktop/runtime.json"] = local.digest(path)
        write(self.root / "state/qpet-program.json", self.manifest)

    def test_program_is_exact_candidate_with_stable_personal_home(self):
        selected = local.program_runtime(self.root, self.home, self.anchor)
        self.assertEqual(selected["assembly"], str(self.root / "apps/qpet/panel/QPet.Panel.dll"))
        self.assertEqual(selected["qpetHome"], str(self.home))
        self.assertEqual(selected["sourceCommit"], "b" * 40)
        self.assertFalse(selected["legacy"])

    def test_runtime_json_cannot_rebind_a_valid_inventory_to_another_program_or_home(self):
        for field, value in (("qpetHome", str(self.directory / "wrong-home")),
                             ("assembly", str(self.home / "builds/old/QPet.Panel.dll")),
                             ("dotnet", str(self.directory / "dotnet.exe")),
                             ("qpetProgramManifest", str(self.anchor / "state/qpet-program.json"))):
            with self.subTest(field=field):
                self.manifest = program(self.root, self.home)
                self.replace_runtime(**{field: value})
                with self.assertRaises(local.LocalFailure):
                    local.program_runtime(self.root, self.home, self.anchor)

    def test_candidate_requires_complete_inventory_and_unchanged_private_dotnet(self):
        for mutation in ("required-resolver", "extra", "changed", "host", "commit", "missing-manifest"):
            with self.subTest(mutation=mutation):
                self.manifest = program(self.root, self.home)
                path = self.root / "apps/qpet/desktop/program-generation.cjs"
                extra = self.root / "apps/qpet/unverified.cjs"
                extra.unlink(missing_ok=True)
                if mutation == "required-resolver":
                    path.unlink(); self.manifest["files"].pop("desktop/program-generation.cjs")
                elif mutation == "extra": write(extra, b"unverified executable")
                elif mutation == "changed": write(path, b"changed source")
                elif mutation == "host": write(Path(self.manifest["dotnet"]), b"replaced host")
                elif mutation == "commit": self.manifest["sourceCommit"] = "c" * 40
                write(self.root / "state/qpet-program.json", self.manifest)
                if mutation == "missing-manifest": (self.root / "state/qpet-program.json").unlink()
                with self.assertRaises(local.LocalFailure):
                    local.program_runtime(self.root, self.home, self.anchor)

    def test_one_pointer_selects_both_program_and_components_and_failed_restart_restores_both(self):
        legacy = self.home / "builds/retained/QPet.Panel.dll"
        host = self.home / "runtime/dotnet.exe"
        write(legacy, b"original Q-PET program"); write(host, b"original dotnet")
        write(self.home / "desktop/runtime.json", {"assembly": str(legacy), "dotnet": str(host), "qpetHome": str(self.home)})
        personal = self.home / "social/settings.json"
        write(personal, {"unknown": {"future": [1, {"private": True}]}})
        original = personal.read_bytes()
        runtime = FakeRuntime(self.anchor, self.home)
        build, panel = runtime.build, runtime.panel
        observed = []

        def build_program(source, root):
            build(source, root)
            program(root, self.home)

        def verify_panel(root, state):
            panel(root, state)
            active = local.active_root(self.anchor, self.home)
            observed.append(local.program_runtime(active, self.home, self.anchor)["assembly"])
            self.assertEqual(personal.read_bytes(), original)

        def prepare(transaction):
            transaction.source.mkdir(parents=True)
            transaction.report["toCommit"] = "b" * 40
            return {"stage": {"status": "ready"}}

        runtime.build, runtime.panel = build_program, verify_panel
        with local.LifecycleLocks(self.anchor, self.home) as locks:
            first = local.Transaction(self.anchor, self.home, "1" * 32, runtime, locks=locks)
            first.execute(prepare)
            self.assertEqual(observed[-1], str(first.new / "apps/qpet/panel/QPet.Panel.dll"))
            second = local.Transaction(self.anchor, self.home, "2" * 32, runtime, locks=locks)
            runtime.fail = "panel"
            with self.assertRaises(local.LocalFailure): second.execute(prepare)
            second.recover("health_failed")
            self.assertEqual(local.active_root(self.anchor, self.home), first.new)
            self.assertEqual(observed[-1], str(first.new / "apps/qpet/panel/QPet.Panel.dll"))
            self.assertTrue(second.new.is_dir(), "Failed generation retains any unique files")
            rollback = local.Transaction(self.anchor, self.home, "3" * 32, runtime, True, locks=locks)
            rollback.execute()
            self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)
            self.assertEqual(observed[-1], str(legacy))
            self.assertEqual(personal.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
