import json
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.upstream.suite_program import current_owner, prepare, ProgramError, recover_desktop_directory, switch

JOB = "a" * 32


class ProgramLifecycleTests(unittest.TestCase):
    def test_linked_archive_store_is_rejected_before_writing_outside_home(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            home, outside = base / "home", base / "outside"
            (home / "desktop").mkdir(parents=True)
            outside.mkdir()
            (home / "desktop/main.cjs").write_text("original")
            try:
                (home / "program-generations").symlink_to(outside, target_is_directory=True)
            except OSError:
                self.skipTest("Creating directory links is not permitted on this host.")
            with self.assertRaises(ProgramError):
                switch(home, JOB)
            self.assertEqual(list(outside.iterdir()), [])
            self.assertEqual((home / "desktop/main.cjs").read_text(), "original")

    def test_private_staging_then_switch_preserves_home_and_shortcut_path(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            home = base / "home"
            (home / "desktop").mkdir(parents=True)
            (home / "desktop/main.cjs").write_text("original")
            (home / "desktop/custom.json").write_text("private")
            (home / "desktop-profile").mkdir()
            profile = home / "desktop-profile/settings.json"
            profile.write_text("private profile")
            (home / "token.json").write_text("private token")
            staging = base / "generation/suite/qpet-program"
            assembly = staging / "builds/test/QPet.Panel.dll"
            assembly.parent.mkdir(parents=True)
            assembly.write_text("candidate")
            dotnet = staging.parent / "runtime/dotnet.exe"
            dotnet.parent.mkdir()
            dotnet.write_text("fixture")
            desktop = staging / "desktop"
            electron = desktop / "node_modules/electron/dist/electron.exe"
            electron.parent.mkdir(parents=True)
            electron.write_text("fixture")
            (desktop / "main.cjs").write_text("new")
            (desktop / "runtime.json").write_text(json.dumps({"assembly": str(assembly), "dotnet": str(dotnet),
                "programLeaseProtocol": 1, "activeProgramProtocol": 1, "dataHome": str(staging), "qpetHome": str(staging), "assemblySha256": hashlib.sha256(assembly.read_bytes()).hexdigest(),
                "desktopMainSha256": hashlib.sha256((desktop / "main.cjs").read_bytes()).hexdigest()}))
            prepare(home, staging, JOB)
            self.assertEqual(current_owner(home), "legacy")
            self.assertEqual((home / "desktop/main.cjs").read_text(), "original")
            switch(home, JOB)
            self.assertEqual(current_owner(home), JOB)
            self.assertEqual((home / "desktop/main.cjs").read_text(), "new")
            self.assertTrue((home / "desktop" / electron.relative_to(desktop)).is_file())
            runtime = json.loads((home / "desktop/runtime.json").read_text())
            self.assertEqual(Path(runtime["assembly"]).read_text(), "candidate")
            self.assertEqual(runtime["qpetHome"], str(home))
            self.assertEqual(profile.read_text(), "private profile")
            self.assertEqual((home / "token.json").read_text(), "private token")
            switch(home, "legacy")
            self.assertEqual(current_owner(home), "legacy")
            self.assertEqual((home / "desktop/custom.json").read_text(), "private")
            switch(home, JOB)
            (home / "desktop/new-private.json").write_text("modified after update")
            with self.assertRaises(ProgramError):
                switch(home, "legacy")
            self.assertEqual((home / "desktop/new-private.json").read_text(), "modified after update")

    def test_crash_between_directory_moves_can_restore_previous_desktop(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "desktop").mkdir()
            (home / "desktop/main.cjs").write_text("original")
            os.replace(home / "desktop", home / ".desktop-program-old")
            self.assertFalse((home / "desktop").exists())
            recover_desktop_directory(home)
            self.assertEqual((home / "desktop/main.cjs").read_text(), "original")
