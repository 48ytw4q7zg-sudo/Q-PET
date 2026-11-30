from __future__ import annotations

from contextlib import ExitStack, contextmanager, redirect_stdout
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import local_update as local
from upstream_lib import git


LOCK_CHILD = """
from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
from local_update import exclusive, LocalFailure
try:
    with exclusive(Path(sys.argv[2])):
        if sys.argv[3] == 'hold':
            print('locked', flush=True)
            sys.stdin.readline()
except LocalFailure as error:
    if error.code == 'update_busy':
        raise SystemExit(23)
    raise
"""


POWERSHELL_LOCK_CHILD = r"""
param([string]$Module, [string]$Root, [string]$Mode)
$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSEdition -eq 'Desktop') { $env:PSModulePath = (Join-Path $PSHOME 'Modules') + ';' + $env:PSModulePath }
Import-Module $Module -Force -DisableNameChecking
$handle = $null
try {
    try { $handle = Enter-QPetSuiteLock $Root }
    catch {
        if ($_.Exception.Message -notlike 'Another Q-PET suite installation or lifecycle operation is in progress.*') { throw }
        [Console]::WriteLine('blocked')
        exit 23
    }
    [Console]::WriteLine('acquired')
    if ($Mode -eq 'hold') { [void][Console]::In.ReadLine() }
}
finally { if ($handle) { $handle.Dispose() } }
"""


def lock_command(root, mode="probe"):
    return [sys.executable, "-c", LOCK_CHILD, str(Path(local.__file__).parent), str(root / "state/control.lock"), mode]


@contextmanager
def competing_lock(root):
    process = subprocess.Popen(lock_command(root, "hold"), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        if process.stdout.readline().strip() != "locked":
            raise AssertionError("The competing lifecycle process did not acquire its fixture lock.")
        yield
    finally:
        process.communicate("\n", timeout=20)
        if process.returncode:
            raise AssertionError("The competing lifecycle process failed.")


def write(path: Path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else json.dumps(content).encode())


def install(root: Path, home: Path, source: Path, revision="old"):
    source.mkdir(parents=True, exist_ok=True)
    write(source / "deploy/components.lock.json", {"components": {"maiOneBot": {"pluginDirectory": "adapter"}}})
    write(source / "vendor/maibot-onebot/plugin.py", revision.encode())
    core = root / "apps/llbot/version/bin/llbot"
    write(core / "llbot.js", revision.encode())
    write(core.parent.parent / "artifacts.sha256.json", {"llbot.js": hashlib.sha256(revision.encode()).hexdigest()})
    paths = {"llbot": str(core / "llbot.js")}
    for field, relative in (("astrbotBridge", "instances/astrbot/data/plugins/bridge"), ("maibotBridge", "instances/maibot/plugins/bridge")):
        directory = root / relative
        paths[field] = str(directory)
        write(directory / "code.py", revision.encode())
        write(directory / ".qpet-managed.json", {"files": {"code.py": hashlib.sha256(revision.encode()).hexdigest()}})
    write(root / "instances/maibot/plugins/adapter/plugin.py", revision.encode())
    write(root / "state/owner.json", {"schemaVersion": 1, "application": "Q-PET Suite"})
    write(root / "state/install.json", {"schemaVersion": 1, "root": str(root), "qpetHome": str(home),
        "repository": str(source), "repositoryCommit": "a" * 40 if revision == "old" else "b" * 40,
        "sourceMode": "Vendor", "paths": paths})
    write(root / "config/suite.json", {"model": {"apiKey": "PRIVATE-test-key"}, "persona": "private persona"})
    write(root / "state/configuration.json", {"configured": True})


class FakeRuntime:
    """Process fixture only; file copying, journals and activation are real."""
    def __init__(self, anchor, home):
        self.anchor, self.home, self.calls, self.fail = anchor, home, [], None

    def call(self, name, root):
        self.calls.append((name, root))
        if self.fail == name and root != self.anchor:
            self.fail = None
            raise local.LocalFailure("health_failed" if name in {"start", "panel"} else "test_failed")

    def build(self, source, root):
        self.call("build", root)
        install(root, self.home, source, "new")

    def test(self, source, root):
        self.call("test", root)

    def configure(self, source, root):
        self.call("configure", root)
        value = local.read(root / "config/suite.json")
        value.setdefault("generatedRuntime", str(root))
        local.atomic(root / "config/suite.json", value)

    def inspect(self, root):
        self.call("inspect", root)
        return {"components": ["astrbot"], "desktop": True}

    def stop_panel(self, root):
        self.call("stop_panel", root)

    def stop(self, root):
        self.call("stop", root)

    def start(self, root, state):
        self.call("start", root)

    def panel(self, root, state):
        self.call("panel", root)
        if local.active_root(self.anchor, self.home) != root:
            raise local.LocalFailure("health_failed")


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.anchor, self.home = self.base / "suite", self.base / "qpet"
        install(self.anchor, self.home, self.base / "repository")
        write(self.home / "social/settings.json", {"apiKey": "PRIVATE-home-key"})
        write(self.home / "chat/history.jsonl", b"private chat history\n")
        write(self.anchor / "instances/astrbot/data/user-plugin/config.toml", b'private = "keep"\n')
        write(self.anchor / "instances/maibot/sessions/chat.sqlite", b"opaque database fixture")
        write(self.anchor / "unknown-user-files/notes.bin", b"unknown private file\0")
        write(self.anchor / "state/user-preferences.json", {"custom": True})
        old = local.read(self.anchor / "state/install.json")
        write(Path(old["paths"]["llbot"]).parent / "data/plugins/user-plugin/data.bin", b"LLBot private plugin data")
        self.runtime = FakeRuntime(self.anchor, self.home)
        self.locks = self.enterContext(local.LifecycleLocks(self.anchor, self.home))

    def transaction(self, number=1, rollback=False):
        return local.Transaction(self.anchor, self.home, f"{number:032x}", self.runtime, rollback, locks=self.locks)

    def prepare(self, transaction):
        transaction.source.mkdir(parents=True)
        transaction.report["toCommit"] = "b" * 40
        return {"stage": {"status": "ready"}}

    def test_apply_without_preview_is_rejected_before_discovery_or_build(self):
        transaction = self.transaction()
        with patch.object(local, "source_snapshot") as source, \
                patch.object(local.manage, "load_configuration", return_value=({}, {})), \
                patch.object(local.manage, "check", return_value={"lastSuccess": {"components": []}}), \
                patch.object(local, "OfficialClient") as client:
            with self.assertRaises(local.LocalFailure) as error:
                transaction.execute()
            self.assertEqual(error.exception.code, "preview_required")
            source.assert_not_called()
            client.assert_not_called()
        self.assertEqual(self.runtime.calls, [])
        self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)

    def test_completed_updates_keep_three_duplicate_backups_and_all_generations(self):
        transactions = []
        for number in range(1, 6):
            transaction = self.transaction(number)
            transaction.execute(self.prepare)
            transactions.append(transaction)
        self.assertEqual(sum((item.directory / "backup").exists() for item in transactions), 3)
        self.assertTrue(all(item.new.is_dir() for item in transactions))
        self.assertEqual(transactions[-1].report["backupRetention"], 3)
        self.assertEqual(transactions[-1].report["backupsRetained"], 3)
        self.assertFalse(transactions[-1].report["retentionProtected"])

    def test_backup_with_only_remaining_personal_snapshot_is_protected(self):
        first = self.transaction()
        first.execute(self.prepare)
        write(self.home / "chat/history.jsonl", b"new private chat history\n")
        for number in range(2, 6):
            latest = self.transaction(number)
            latest.execute(self.prepare)
        self.assertEqual((first.directory / "backup/qpet/chat/history.jsonl").read_bytes(), b"private chat history\n")
        self.assertEqual(latest.report["backupsRetained"], 4)
        self.assertTrue(latest.report["retentionProtected"])
        self.assertTrue(first.new.is_dir(), "Backup retention must never delete a program/data generation")

    def test_incomplete_or_unverified_backup_is_retained_without_masking_success(self):
        pending = self.anchor / "updates" / ("f" * 32) / "backup"
        write(pending / "qpet/only-copy.bin", b"unique interrupted snapshot")
        for number in range(1, 5):
            latest = self.transaction(number)
            latest.execute(self.prepare)
        self.assertEqual((pending / "qpet/only-copy.bin").read_bytes(), b"unique interrupted snapshot")
        self.assertEqual(latest.report["status"], "completed")
        self.assertEqual(latest.report["backupsRetained"], 4)
        self.assertTrue(latest.report["retentionProtected"])

    def test_backup_changed_after_inventory_is_never_pruned_as_a_duplicate(self):
        first = self.transaction()
        first.execute(self.prepare)
        saved = first.directory / "backup/qpet/chat/history.jsonl"
        saved.write_bytes(b"the user's only annotated backup")
        for number in range(2, 5):
            latest = self.transaction(number)
            latest.execute(self.prepare)
        self.assertEqual(saved.read_bytes(), b"the user's only annotated backup")
        self.assertTrue(latest.report["retentionProtected"])

    def test_explicit_external_panel_data_is_backed_up_without_moving_or_rewriting_it(self):
        data = self.base / "external-personal-data"
        write(data / "social/settings.json", {"unknown": {"apiKey": "PRIVATE-external-key", "future": [1, 2]}})
        write(data / "memory/chat.db", b"external memory bytes")
        before = {path.relative_to(data).as_posix(): path.read_bytes() for path in local.files(data)}
        with patch.dict(os.environ, {"Q_PET_DATA_DIR": str(data)}):
            transaction = self.transaction()
            transaction.execute(self.prepare)
        inventory = local.read(transaction.directory / "backup/inventory.json")
        self.assertEqual(set(inventory["data"]), set(before))
        for name, content in before.items():
            self.assertEqual((data / name).read_bytes(), content)
            self.assertEqual((transaction.directory / "backup/data" / name).read_bytes(), content)
            self.assertEqual(inventory["data"][name]["sha256"], hashlib.sha256(content).hexdigest())

    def test_panel_data_nested_in_home_is_not_duplicated_and_unsafe_external_root_blocks_before_build(self):
        nested = self.home / "social"
        with patch.dict(os.environ, {"Q_PET_DATA_DIR": str(nested)}):
            transaction = self.transaction()
            transaction.execute(self.prepare)
        self.assertNotIn("data", local.read(transaction.directory / "backup/inventory.json"))
        self.runtime.calls.clear()
        for invalid in ("relative-data", str(self.anchor), str(self.base)):
            with self.subTest(invalid=invalid), patch.dict(os.environ, {"Q_PET_DATA_DIR": invalid}):
                with self.assertRaises(local.LocalFailure): self.transaction(2).execute(self.prepare)
        self.assertFalse(self.runtime.calls)

    def assert_lock_state(self, root, *, busy):
        result = subprocess.run(lock_command(root), capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 23 if busy else 0, result.stderr.decode(errors="replace"))

    def pending_second_generation(self):
        first = self.transaction()
        first.execute(self.prepare)
        second = self.transaction(2)
        with patch.object(self.runtime, "panel", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                second.execute(self.prepare)
        self.locks.close()  # Simulate OS handle cleanup after a killed worker.
        self.runtime.calls.clear()
        return first, second

    def test_windows_smoke_preflight_logs_do_not_reserve_transaction_directory(self):
        write(self.home / "desktop/runtime.json", {"fixture": "retained entry must not change"})
        spec = importlib.util.spec_from_file_location("qpet_smoke_local_update", Path(__file__).with_name("smoke_local_update.py"))
        smoke = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(smoke)

        class ReachedBuild(Exception):
            pass

        self.runtime.shell = "synthetic-powershell"
        self.runtime.log_directory = None
        self.runtime.log_number = 0
        logs = []

        def probe(argv, code, timeout, *, log):
            self.assertTrue(log)
            if self.runtime.log_directory is not None:
                self.runtime.log_number += 1
                directory = Path(self.runtime.log_directory)
                write(directory / f"{self.runtime.log_number:02d}-{code}.log", b"synthetic process probe passed\n")
                logs.append(directory)

        def build(source, root):
            self.assertTrue(root.parent.is_dir(), "execute must create its own transaction directory")
            self.assertFalse((root.parent / "logs").exists(), "preflight must not write transaction logs")
            self.assertEqual(self.runtime.log_directory, root.parent / "logs")
            raise ReachedBuild

        self.runtime.run = probe
        result = subprocess.CompletedProcess([], 0, ("b" * 40 + "\n").encode(), b"")
        with patch.object(local, "WindowsRuntime", return_value=self.runtime), patch.object(smoke, "git", return_value=result), \
                patch.object(self.runtime, "build", side_effect=build), patch.dict(os.environ, {"RUNNER_TEMP": str(self.base)}), \
                redirect_stdout(io.StringIO()), self.assertRaises(ReachedBuild):
            smoke.exercise(self.base / "repository", self.anchor, self.home, self.locks)
        self.assertEqual(len(logs), 1)
        self.assertFalse(logs[0].is_relative_to(self.anchor / "updates"))
        self.assertFalse(logs[0].exists(), "synthetic probe logs must be cleaned up")

    @unittest.skipUnless(os.name == "nt", "The actual PowerShell FileShare.None contract requires Windows")
    def test_windows_lifecycle_locks_exclude_powershell_and_python_bidirectionally(self):
        script = self.base / "cross-language-lock.ps1"
        script.write_text(POWERSHELL_LOCK_CHILD, "utf-8")
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        module = Path(local.__file__).parents[1] / "suite/QPetSuite.psm1"
        command = [str(shell), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                   "-Module", str(module), "-Root", str(self.anchor), "-Mode"]

        blocked = subprocess.run([*command, "probe"], capture_output=True, text=True, timeout=20)
        self.assertEqual(blocked.returncode, 23, blocked.stdout + blocked.stderr)
        self.assertIn("blocked", blocked.stdout)
        self.locks.close()

        process = subprocess.Popen([*command, "hold"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        try:
            self.assertEqual(process.stdout.readline().strip(), "acquired")
            with self.assertRaisesRegex(local.LocalFailure, "update_busy"):
                with local.exclusive(self.anchor / "state/control.lock"):
                    self.fail("Python acquired a lock while PowerShell FileShare.None still held it")
        finally:
            stdout, stderr = process.communicate("\n", timeout=20)
            self.assertEqual(process.returncode, 0, stdout + stderr)

        released = subprocess.run([*command, "probe"], capture_output=True, text=True, timeout=20)
        self.assertEqual(released.returncode, 0, released.stdout + released.stderr)
        self.assertIn("acquired", released.stdout)
        with local.exclusive(self.anchor / "state/control.lock"):
            pass

    def test_worker_holds_both_generations_through_failed_activation_and_recovery(self):
        first = self.transaction()
        first.execute(self.prepare)
        self.locks.close()
        old = first.new
        execute, build, test, call = local.Transaction.execute, self.runtime.build, self.runtime.test, self.runtime.call
        candidate, observed = {}, []
        def build_unlocked(source, root):
            build(source, root)
            candidate["root"] = root
            self.assert_lock_state(root, busy=False)
        def test_unlocked(source, root):
            test(source, root)
            self.assert_lock_state(root, busy=False)
        def critical(name, root):
            if name in {"inspect", "stop_panel", "stop", "configure", "start", "panel"}:
                for owned in (self.anchor, old, candidate["root"]):
                    self.assert_lock_state(owned, busy=True)
                observed.append((name, root))
            call(name, root)
        self.runtime.fail = "panel"
        with local.exclusive(self.anchor / "state/control.lock"), patch.object(local, "WindowsRuntime", return_value=self.runtime), \
                patch.object(local.Transaction, "execute", lambda transaction: execute(transaction, self.prepare)), \
                patch.object(self.runtime, "build", side_effect=build_unlocked), patch.object(self.runtime, "test", side_effect=test_unlocked), \
                patch.object(self.runtime, "call", side_effect=critical):
            result = local.work(self.anchor, self.home, f"{2:032x}", False)
        self.assertEqual(result, 1)
        self.assertEqual(local.active_root(self.anchor, self.home), old)
        self.assertIn(("panel", candidate["root"]), observed)
        self.assertIn(("panel", old), observed)
        self.assertTrue(local.read(self.anchor / local.REPORT)["autoRolledBack"])
        for root in (old, candidate["root"]):
            self.assert_lock_state(root, busy=False)

    def test_busy_candidate_is_rejected_before_old_processes_or_pointer_are_changed(self):
        first = self.transaction()
        first.execute(self.prepare)
        self.locks.close()
        before = {name: (self.anchor / name).read_bytes() for name in (local.POINTER, local.JOURNAL)}
        private = (first.new / "config/suite.json").read_bytes()
        self.runtime.calls.clear()
        execute, test = local.Transaction.execute, self.runtime.test
        with ExitStack() as competitor:
            def occupied(source, root):
                test(source, root)
                competitor.enter_context(competing_lock(root))
            with local.exclusive(self.anchor / "state/control.lock"), patch.object(local, "WindowsRuntime", return_value=self.runtime), \
                    patch.object(local.Transaction, "execute", lambda transaction: execute(transaction, self.prepare)), \
                    patch.object(self.runtime, "test", side_effect=occupied):
                result = local.work(self.anchor, self.home, f"{2:032x}", False)
        self.assertEqual(result, 1)
        self.assertFalse(any(name in {"inspect", "stop", "stop_panel", "start", "panel"} for name, _ in self.runtime.calls))
        for name, content in before.items():
            self.assertEqual((self.anchor / name).read_bytes(), content)
        self.assertEqual((first.new / "config/suite.json").read_bytes(), private)
        self.assertEqual(local.read(self.anchor / local.REPORT)["errorCode"], "update_busy")

    def test_worker_handoff_busy_old_or_target_blocks_prior_and_timeout_recovery(self):
        first, second = self.pending_second_generation()
        report = local.read(self.anchor / local.REPORT)
        before = {self.anchor / name: (self.anchor / name).read_bytes() for name in (local.POINTER, local.JOURNAL)}
        before.update({root / "config/suite.json": (root / "config/suite.json").read_bytes() for root in (first.new, second.new)})
        for root in (first.new, second.new):
            for recover_only in (False, True):
                with self.subTest(root=root, recover_only=recover_only):
                    local.atomic(self.anchor / local.REPORT, report)
                    self.runtime.calls.clear()
                    with competing_lock(root), local.exclusive(self.anchor / "state/control.lock"), \
                            patch.object(local, "WindowsRuntime", return_value=self.runtime):
                        job = second.job if recover_only else f"{3:032x}"
                        result = local.work(self.anchor, self.home, job, False, recover_only=recover_only)
                    self.assertEqual(result, 1)
                    self.assertEqual(self.runtime.calls, [])
                    for path, content in before.items():
                        self.assertEqual(path.read_bytes(), content)
                    failed = local.read(self.anchor / local.REPORT)
                    self.assertTrue(failed["recoveryRequired"])
                    self.assertEqual(failed["errorCode"], "rollback_failed")
                    self.assertFalse(failed["activated"] or failed["healthVerified"])

    def test_prior_recovery_locks_remain_held_until_following_work_finishes(self):
        first, second = self.pending_second_generation()
        call = self.runtime.call
        observed = []
        def guarded(name, root):
            for owned in (first.new, second.new):
                self.assert_lock_state(owned, busy=True)
            observed.append((name, root))
            call(name, root)
        def no_updates(transaction):
            self.assertEqual(local.read(self.anchor / local.JOURNAL)["phase"], "recovered")
            for owned in (first.new, second.new):
                self.assert_lock_state(owned, busy=True)
            transaction.finish("no_updates")
        with local.exclusive(self.anchor / "state/control.lock"), patch.object(local, "WindowsRuntime", return_value=self.runtime), \
                patch.object(self.runtime, "call", side_effect=guarded), patch.object(local.Transaction, "execute", side_effect=no_updates, autospec=True):
            result = local.work(self.anchor, self.home, f"{3:032x}", False)
        self.assertEqual(result, 0)
        self.assertIn(("stop", second.new), observed)
        self.assertIn(("panel", first.new), observed)
        self.assertEqual(local.active_root(self.anchor, self.home), first.new)
        self.assertEqual(local.read(self.anchor / local.REPORT)["status"], "no_updates")
        for root in (first.new, second.new):
            self.assert_lock_state(root, busy=False)

    def test_verified_replay_requires_target_lock_and_cannot_claim_success_when_busy(self):
        transaction = self.transaction()
        atomic = local.atomic
        def interrupted(path, value):
            if path == self.anchor / local.REPORT and value.get("status") == "completed":
                raise KeyboardInterrupt()
            atomic(path, value)
        with patch.object(local, "atomic", side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):
                transaction.execute(self.prepare)
        self.locks.close()
        self.runtime.calls.clear()
        journal = (self.anchor / local.JOURNAL).read_bytes()
        pointer = (self.anchor / local.POINTER).read_bytes()
        with competing_lock(transaction.new), local.exclusive(self.anchor / "state/control.lock"), \
                patch.object(local, "WindowsRuntime", return_value=self.runtime):
            result = local.work(self.anchor, self.home, transaction.job, False, recover_only=True)
        self.assertEqual(result, 1)
        self.assertEqual(self.runtime.calls, [])
        self.assertEqual((self.anchor / local.JOURNAL).read_bytes(), journal)
        self.assertEqual((self.anchor / local.POINTER).read_bytes(), pointer)
        report = local.read(self.anchor / local.REPORT)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(report["recoveryRequired"])
        self.assertFalse(report["activated"] or report["healthVerified"])

    def test_activation_preserves_every_private_byte_and_verifies_new_code(self):
        before = {str(path.relative_to(self.home)): path.read_bytes() for path in local.files(self.home)}
        transaction = self.transaction()
        transaction.execute(self.prepare)
        report = local.read(self.anchor / local.REPORT)
        self.assertEqual(report["status"], "completed")
        self.assertTrue(report["activated"] and report["healthVerified"] and report["backupVerified"])
        self.assertEqual(local.active_root(self.anchor, self.home), transaction.new)
        self.assertEqual(local.read(transaction.new / "config/suite.json")["model"]["apiKey"], "PRIVATE-test-key")
        self.assertEqual((transaction.new / "unknown-user-files/notes.bin").read_bytes(), b"unknown private file\0")
        self.assertEqual((transaction.new / "instances/maibot/sessions/chat.sqlite").read_bytes(), b"opaque database fixture")
        self.assertEqual((transaction.new / "instances/maibot/plugins/bridge/code.py").read_bytes(), b"new")
        self.assertEqual(local.plugin_sources(transaction.new, local.installed(transaction.new, self.home))[transaction.new / "instances/maibot/plugins/bridge/code.py"], hashlib.sha256(b"new").hexdigest())
        self.assertEqual({str(path.relative_to(self.home)): path.read_bytes() for path in local.files(self.home)}, before)
        public = json.dumps(report)
        self.assertNotIn("PRIVATE-", public)
        self.assertNotIn(str(self.home), public)
        self.assertLess(self.runtime.calls.index(("test", transaction.new)), self.runtime.calls.index(("stop", self.anchor)))
        self.assertLess(self.runtime.calls.index(("configure", transaction.new)), self.runtime.calls.index(("start", transaction.new)))

    def test_failed_health_restores_pointer_old_processes_and_original_data(self):
        transaction = self.transaction()
        self.runtime.fail = "panel"
        with self.assertRaises(local.LocalFailure):
            transaction.execute(self.prepare)
        transaction.recover("health_failed")
        report = local.read(self.anchor / local.REPORT)
        self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)
        self.assertEqual(report["status"], "failed")
        self.assertFalse(report["activated"])
        self.assertTrue(report["autoRolledBack"])
        self.assertEqual(local.read(self.anchor / "config/suite.json")["model"]["apiKey"], "PRIVATE-test-key")
        self.assertEqual(self.runtime.calls[-1], ("panel", self.anchor))
        self.assertTrue(transaction.new.is_dir())

    def test_build_test_failure_never_stops_or_switches_the_old_installation(self):
        transaction = self.transaction()
        self.runtime.fail = "test"
        with self.assertRaises(local.LocalFailure):
            transaction.execute(self.prepare)
        transaction.recover("test_failed")
        self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)
        self.assertFalse(any(name in {"stop", "stop_panel", "start", "panel"} for name, _ in self.runtime.calls))
        self.assertFalse(local.read(self.anchor / local.REPORT)["autoRolledBack"])

    def test_rollback_retains_new_data_and_never_overwrites_shared_qpet_home(self):
        update = self.transaction()
        update.execute(self.prepare)
        write(update.new / "instances/maibot/sessions/after-update.txt", b"new conversation")
        write(self.home / "chat/after-update.txt", b"new desktop conversation")
        rollback = self.transaction(2, rollback=True)
        rollback.execute()
        report = local.read(self.anchor / local.REPORT)
        self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)
        self.assertEqual(report["status"], "rolled_back")
        self.assertEqual(report["dataPolicy"], "previous-generation-snapshot")
        self.assertTrue(report["retainedNewerData"])
        self.assertEqual((update.new / "instances/maibot/sessions/after-update.txt").read_bytes(), b"new conversation")
        self.assertEqual((self.home / "chat/after-update.txt").read_bytes(), b"new desktop conversation")
        self.assertFalse((self.anchor / "instances/maibot/sessions/after-update.txt").exists())

    def test_rollback_legacy_wrapper_uses_selected_root_and_failure_restores_newer_pointer(self):
        update = self.transaction()
        update.execute(self.prepare)
        rollback = self.transaction(2, rollback=True)
        start = self.runtime.start
        def legacy_start(target, state):
            self.assertEqual(local.active_root(self.anchor, self.home), target)
            if target == self.anchor:
                raise local.LocalFailure("health_failed")
            start(target, state)
        with patch.object(self.runtime, "start", side_effect=legacy_start):
            with self.assertRaises(local.LocalFailure) as failure:
                rollback.execute()
            rollback.recover(failure.exception.code)
        self.assertEqual(local.active_root(self.anchor, self.home), update.new)
        report = local.read(self.anchor / local.REPORT)
        self.assertTrue(report["autoRolledBack"])
        self.assertFalse(report["healthVerified"])

    def test_interrupted_published_transaction_recovers_from_durable_journal(self):
        transaction = self.transaction()
        with patch.object(self.runtime, "panel", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                transaction.execute(self.prepare)
        self.assertEqual(local.active_root(self.anchor, self.home), transaction.new)
        recovered = local.Transaction(self.anchor, self.home, transaction.job, self.runtime, locks=self.locks)
        recovered.recover("interrupted")
        self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)
        self.assertEqual(local.read(self.anchor / local.JOURNAL)["phase"], "recovered")

    def test_verified_commit_point_replays_report_instead_of_rolling_back(self):
        transaction = self.transaction()
        original = local.atomic
        def interrupted(path, value):
            if path == self.anchor / local.REPORT and value.get("status") == "completed":
                raise KeyboardInterrupt()
            original(path, value)
        with patch.object(local, "atomic", side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):
                transaction.execute(self.prepare)
        self.assertEqual(local.read(self.anchor / local.JOURNAL)["phase"], "verified")
        recovered = local.Transaction(self.anchor, self.home, transaction.job, self.runtime, locks=self.locks)
        recovered.recover("interrupted")
        self.assertEqual(local.active_root(self.anchor, self.home), transaction.new)
        self.assertEqual(local.read(self.anchor / local.REPORT)["status"], "completed")

    def test_new_request_cannot_hide_a_failed_prior_recovery_with_no_updates(self):
        transaction = self.transaction()
        with patch.object(self.runtime, "panel", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                transaction.execute(self.prepare)
        self.locks.close()  # A killed worker releases its generation handles.
        self.runtime.fail = "stop"
        with local.exclusive(self.anchor / "state/control.lock"), patch.object(local, "WindowsRuntime", return_value=self.runtime), patch.object(local.Transaction, "execute") as execute:
            result = local.work(self.anchor, self.home, f"{2:032x}", False)
        self.assertEqual(result, 1)
        execute.assert_not_called()
        self.assertEqual(local.read(self.anchor / local.JOURNAL)["jobId"], transaction.job)
        report = local.read(self.anchor / local.REPORT)
        self.assertEqual(report["errorCode"], "rollback_failed")
        self.assertTrue(report["recoveryRequired"])
        self.assertFalse(report["activated"] or report["healthVerified"])

    def test_modified_managed_plugin_is_preserved_and_blocks_activation(self):
        changed = self.anchor / "instances/maibot/plugins/bridge/code.py"
        changed.write_bytes(b"personal code edit")
        transaction = self.transaction()
        with self.assertRaises(local.LocalFailure) as error:
            transaction.execute(self.prepare)
        self.assertEqual(error.exception.code, "configuration_failed")
        transaction.recover(error.exception.code)
        self.assertEqual(changed.read_bytes(), b"personal code edit")
        self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)

    def test_deleted_managed_plugin_source_blocks_instead_of_silently_restoring_it(self):
        changed = self.anchor / "instances/maibot/plugins/bridge/code.py"
        changed.unlink()
        transaction = self.transaction()
        with self.assertRaises(local.LocalFailure) as error:
            transaction.execute(self.prepare)
        transaction.recover(error.exception.code)
        self.assertFalse(changed.exists())
        self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)

    def test_new_managed_source_cannot_overwrite_existing_personal_plugin_data(self):
        relative = Path("instances/maibot/plugins/adapter/personal.toml")
        personal = self.anchor / relative
        write(personal, b'private_setting = "keep"\n')
        original_build = self.runtime.build
        def add_upstream_file(source, root):
            original_build(source, root)
            write(source / "vendor/maibot-onebot/personal.toml", b'private_setting = "new default"\n')
            write(root / relative, b'private_setting = "new default"\n')
        transaction = self.transaction()
        with patch.object(self.runtime, "build", side_effect=add_upstream_file):
            with self.assertRaises(local.LocalFailure) as error:
                transaction.execute(self.prepare)
        self.assertEqual(error.exception.code, "configuration_failed")
        transaction.recover(error.exception.code)
        self.assertEqual(personal.read_bytes(), b'private_setting = "keep"\n')
        self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)
        self.assertTrue(local.read(self.anchor / local.REPORT)["autoRolledBack"])

    def test_new_management_marker_cannot_overwrite_unmanaged_personal_file(self):
        relative = Path("instances/maibot/plugins/another-bridge")
        personal = self.anchor / relative / ".qpet-managed.json"
        write(personal, b"private marker data")
        original_build = self.runtime.build
        def move_bridge(source, root):
            original_build(source, root)
            original = root / "instances/maibot/plugins/bridge"
            original.rename(root / relative)
            state = local.installed(root, self.home)
            state["paths"]["maibotBridge"] = str(root / relative)
            local.atomic(root / "state/install.json", state)
        transaction = self.transaction()
        with patch.object(self.runtime, "build", side_effect=move_bridge):
            with self.assertRaises(local.LocalFailure) as error:
                transaction.execute(self.prepare)
        self.assertEqual(error.exception.code, "configuration_failed")
        transaction.recover(error.exception.code)
        self.assertEqual(personal.read_bytes(), b"private marker data")
        self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)

    def test_deleted_managed_llbot_file_blocks_switch_and_keeps_personal_deletion(self):
        state = local.installed(self.anchor, self.home)
        core = Path(state["paths"]["llbot"]).parent
        deleted = core / "data/plugins/managed/plugin.js"
        write(deleted, b"managed plugin code")
        manifest = core.parent.parent / "artifacts.sha256.json"
        managed = local.read(manifest)
        managed[deleted.relative_to(core).as_posix()] = local.digest(deleted)
        local.atomic(manifest, managed)
        deleted.unlink()
        transaction = self.transaction()
        with self.assertRaises(local.LocalFailure) as error:
            transaction.execute(self.prepare)
        self.assertEqual(error.exception.code, "configuration_failed")
        transaction.recover(error.exception.code)
        self.assertFalse(deleted.exists())
        self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)

    def test_configure_cannot_drop_a_future_private_setting_or_change_a_saved_key(self):
        transaction = self.transaction()
        def dropped(source, root):
            local.atomic(root / "config/suite.json", {"model": {"apiKey": "replaced"}})
        with patch.object(self.runtime, "configure", side_effect=dropped):
            with self.assertRaises(local.LocalFailure) as error:
                transaction.execute(self.prepare)
        self.assertEqual(error.exception.code, "configuration_failed")
        transaction.recover(error.exception.code)
        self.assertEqual(local.read(self.anchor / "config/suite.json")["model"]["apiKey"], "PRIVATE-test-key")
        self.assertEqual(local.active_root(self.anchor, self.home), self.anchor)

    def test_pointer_cannot_select_arbitrary_installations_or_another_home(self):
        transaction = self.transaction()
        transaction.execute(self.prepare)
        pointer = local.read(self.anchor / local.POINTER)
        pointer["activeRoot"] = str(self.base / "unrelated")
        local.atomic(self.anchor / local.POINTER, pointer)
        with self.assertRaises(local.LocalFailure):
            local.active_root(self.anchor, self.home)

    @unittest.skipIf(os.name == "nt", "Unprivileged Windows symlink creation is not assumed")
    def test_linked_personal_data_blocks_copy_without_following_outside(self):
        outside = self.base / "outside-secret"
        outside.write_bytes(b"external")
        (self.anchor / "unknown-user-files/link").symlink_to(outside)
        transaction = self.transaction()
        with self.assertRaises(local.LocalFailure):
            transaction.execute(self.prepare)
        self.assertEqual(outside.read_bytes(), b"external")
        self.assertFalse((self.anchor / local.POINTER).exists())


class SourceSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.source = self.base / "release-zip"
        paths = ["tools/Install-QPetSuite.ps1", "tools/upstream/manage.py", "deploy/components.lock.json", "deploy/upstream-policy.json", "vendor/maibot/local-patch.py"]
        for path in paths:
            write(self.source / path, ("public " + path).encode())
        (self.source / "SHA256SUMS.txt").write_text("".join(local.digest(self.source / path) + "  " + path + "\n" for path in paths))
        write(self.source / ".runtime/suite/config/suite.json", {"key": "PRIVATE"})
        write(self.source / "deploy/local/private.json", {"key": "PRIVATE"})

    def test_release_zip_without_git_becomes_isolated_real_git_and_retains_local_patch(self):
        (self.source / "vendor/maibot/local-patch.py").write_bytes(b"local patched source")
        destination = self.base / "isolated"
        commit = local.source_snapshot(self.source, destination)
        self.assertRegex(commit, r"^[0-9a-f]{40}$")
        self.assertEqual(git(destination, "show", "HEAD:vendor/maibot/local-patch.py").stdout, b"local patched source")
        self.assertFalse((destination / ".runtime").exists())
        self.assertFalse((destination / "deploy/local").exists())
        self.assertEqual(git(destination, "remote", "-v").stdout, b"")
        self.assertFalse((self.source / ".git").exists())

    def test_secret_path_cannot_be_smuggled_into_import_ledger(self):
        with (self.source / "SHA256SUMS.txt").open("a") as stream:
            stream.write("a" * 64 + "  deploy/local/private.json\n")
        with self.assertRaises(local.LocalFailure):
            local.source_snapshot(self.source, self.base / "isolated")

    def test_release_mode_index_restores_windows_execute_and_link_placeholders(self):
        files = {line.partition("  ")[2] for line in (self.source / "SHA256SUMS.txt").read_text().splitlines()} | {"SHA256SUMS.txt"}
        index = {"schemaVersion": 1, "commit": "a" * 40, "files": {
            name: {"mode": "100644", "blob": local.blob_digest(self.source / name)} for name in files}}
        executable = "tools/Install-QPetSuite.ps1"
        index["files"][executable]["mode"] = "100755"
        link = "vendor/maibot/local-patch.py"
        (self.source / link).write_bytes(b"../../tools/Install-QPetSuite.ps1")
        index["files"][link] = {"mode": "120000", "blob": local.blob_digest(self.source / link)}
        write(self.source / "RELEASE-GIT-INDEX.json", index)
        write(self.source / "RELEASE-MANIFEST.json", {"commit": "a" * 40})
        destination = self.base / "isolated"
        local.source_snapshot(self.source, destination)
        actual = git(destination, "ls-tree", "-r", "HEAD").stdout.decode()
        self.assertIn("100755 blob " + index["files"][executable]["blob"] + "\t" + executable, actual)
        self.assertIn("120000 blob " + index["files"][link]["blob"] + "\t" + link, actual)
        self.assertEqual(git(destination, "status", "--porcelain").stdout, b"")

    def test_actual_git_index_execute_mode_is_preserved_even_on_plain_files(self):
        git(self.source, "init", "--quiet", isolated=True)
        git(self.source, "add", "--", "tools", "vendor", "deploy/components.lock.json", "deploy/upstream-policy.json", "SHA256SUMS.txt", isolated=True)
        git(self.source, "update-index", "--chmod=+x", "tools/Install-QPetSuite.ps1", isolated=True)
        destination = self.base / "isolated"
        local.source_snapshot(self.source, destination)
        self.assertTrue(git(destination, "ls-files", "--stage", "tools/Install-QPetSuite.ps1").stdout.startswith(b"100755 "))

    @unittest.skipUnless(os.name == "nt", "Windows short directory aliases require Win32")
    def test_windows_short_path_alias_keeps_the_same_git_repository_identity(self):
        import ctypes
        from ctypes import wintypes
        get_short = ctypes.WinDLL("kernel32", use_last_error=True).GetShortPathNameW
        get_short.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
        get_short.restype = wintypes.DWORD
        size = get_short(str(self.source), None, 0)
        if not size:
            self.skipTest("The fixture filesystem does not provide Windows short names")
        buffer = ctypes.create_unicode_buffer(size)
        length = get_short(str(self.source), buffer, size)
        self.assertGreater(length, 0)
        self.assertLess(length, size)
        alias = Path(buffer.value)
        if alias == self.source:
            self.skipTest("The fixture filesystem does not create a distinct short alias")
        self.assertTrue(alias.samefile(self.source))
        git(self.source, "init", "--quiet", isolated=True)
        git(self.source, "add", "--", "tools", "vendor", "deploy/components.lock.json", "deploy/upstream-policy.json", "SHA256SUMS.txt", isolated=True)
        git(self.source, "update-index", "--chmod=+x", "tools/Install-QPetSuite.ps1", isolated=True)
        destination = self.base / "isolated"
        local.source_snapshot(alias, destination)
        self.assertTrue(git(destination, "ls-files", "--stage", "tools/Install-QPetSuite.ps1").stdout.startswith(b"100755 "))

    def test_git_reported_top_must_be_the_same_real_directory(self):
        git(self.source, "init", "--quiet", isolated=True)
        outside = self.base / "another-repository"
        outside.mkdir()
        result = local.subprocess.CompletedProcess([], 0, (str(outside) + "\n").encode(), b"")
        with patch.object(local, "git", return_value=result), self.assertRaisesRegex(local.LocalFailure, "source_invalid"):
            local.source_snapshot(self.source, self.base / "isolated")
        self.assertFalse((self.base / "isolated").exists())

    def test_copy_verifies_byte_identity_even_if_source_changes_during_copy(self):
        source, target = self.base / "source", self.base / "target"
        source.write_bytes(b"before")
        real_copy = shutil.copy2
        def changed(left, right):
            real_copy(left, right)
            source.write_bytes(b"after")
        with patch.object(shutil, "copy2", side_effect=changed):
            with self.assertRaises(local.LocalFailure):
                local.copy_verified(source, target)


if __name__ == "__main__":
    unittest.main()
