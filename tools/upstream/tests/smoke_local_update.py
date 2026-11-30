"""Exercise real install, isolated runtime tests, activation and rollback in CI.

The candidate uses the exact already-reviewed checkout so this gate never
depends on whatever upstream release appears during a pull-request build.
The production preparation path remains official API + verified three-way Git;
its independent tests cover discovery/merging. No update CLI test bypass exists.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import local_update as local
from upstream_lib import git


GENERATION_CHECK = r"""
param([string]$SelectedRoot, [string]$InactiveRoot, [string]$QPetHome, [string]$ExpectedPanel, [int]$PreviousDesktopPid = 0)
$ErrorActionPreference = 'Stop'
$selected = Get-Content -LiteralPath (Join-Path $SelectedRoot 'state/install.json') -Raw | ConvertFrom-Json
$inactive = if ($InactiveRoot) { Get-Content -LiteralPath (Join-Path $InactiveRoot 'state/install.json') -Raw | ConvertFrom-Json } else { $null }
$processes = @(Get-CimInstance Win32_Process -ErrorAction Stop)
foreach ($component in @('astrbot', 'maibot')) {
    $entry = [string]$selected.paths.$component
    $directory = Join-Path $SelectedRoot ('runtime\uv-tools\' + $component + '\')
    $matching = @($processes | Where-Object {
        $_.ExecutablePath -and ($_.ExecutablePath -ieq $entry -or
            $_.ExecutablePath.StartsWith($directory, [StringComparison]::OrdinalIgnoreCase))
    })
    if (!$matching.Count) { throw 'The selected generation has no actual backend process from its own runtime.' }
    if ($inactive) {
        $oldEntry = [string]$inactive.paths.$component
        $oldDirectory = Join-Path $InactiveRoot ('runtime\uv-tools\' + $component + '\')
        $oldProcesses = @($processes | Where-Object {
            $_.ExecutablePath -and ($_.ExecutablePath -ieq $oldEntry -or
                $_.ExecutablePath.StartsWith($oldDirectory, [StringComparison]::OrdinalIgnoreCase))
        })
        if ($oldProcesses.Count) { throw 'The inactive generation still has a backend process.' }
    }
}
if ($QPetHome) {
    $program = Get-Content -LiteralPath (Join-Path $QPetHome 'desktop/runtime.json') -Raw | ConvertFrom-Json
    $stamp = Get-Content -LiteralPath (Join-Path $QPetHome 'desktop-status.json') -Raw | ConvertFrom-Json
    if ($program.assembly -ine $ExpectedPanel) { throw 'The selected Q-PET program is not the expected build.' }
    $electron = Join-Path $QPetHome 'desktop/node_modules/electron/dist/electron.exe'
    $desktop = @($processes | Where-Object { $_.ProcessId -eq [int]$stamp.pid -and $_.ExecutablePath -ieq $electron })
    if ($desktop.Count -ne 1 -or @('sprite', 'live2d', 'loading') -cnotcontains $stamp.renderer) { throw 'The real Electron desktop is not running with a renderer stamp.' }
    if ($PreviousDesktopPid -and @($processes | Where-Object { $_.ProcessId -eq $PreviousDesktopPid }).Count) { throw 'The previous Electron process survived the program switch.' }
    $panels = @($processes | Where-Object {
        $_.ExecutablePath -and [IO.Path]::GetFileName($_.ExecutablePath) -ieq 'dotnet.exe' -and
        $_.CommandLine -and $_.CommandLine.IndexOf($ExpectedPanel, [StringComparison]::OrdinalIgnoreCase) -ge 0 -and
        $_.CommandLine -match '(?i)(?:^|\s)"?--serve"?(?:\s|$)'
    })
    if (!$panels.Count) { throw 'The exact selected Q-PET assembly has no serving panel process.' }
}
Write-Output 'Actual backend executable paths match the selected generation.'
"""


LIFECYCLE_LOCK_CHECK = r"""
param([string]$OldRoot, [string]$TargetRoot)
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $TargetRoot 'control/tools/suite/QPetSuite.psm1') -Force -DisableNameChecking
foreach ($root in @($OldRoot, $TargetRoot)) {
    if (!(Test-Path -LiteralPath (Join-Path $root 'state/control.lock') -PathType Leaf)) { throw 'The lifecycle lock does not exist.' }
    $handle = $null
    $blocked = $false
    try { $handle = Enter-QPetSuiteLock $root }
    catch {
        if ($_.Exception.Message -notlike 'Another Q-PET suite installation or lifecycle operation is in progress.*') { throw }
        $blocked = $true
    }
    finally { if ($handle) { $handle.Dispose() } }
    if (!$blocked) { throw 'A competing Windows lifecycle operation acquired a generation during the update transaction.' }
}
Write-Output 'Actual Windows lifecycle FileShare.None locks reject both transaction generations.'
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--qpet-home", required=True, type=Path)
    args = parser.parse_args()
    repository = Path(__file__).resolve().parents[3]
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or Path(os.environ.get("GITHUB_WORKSPACE", "")).resolve() != repository
            or not os.environ.get("RUNNER_TEMP")):
        raise RuntimeError("This fixture requires a disposable Windows GitHub Actions checkout.")
    anchor, home = local.plain(args.root), local.plain(args.qpet_home)
    if not anchor.is_relative_to(repository / ".runtime") or not home.is_relative_to(repository / ".runtime"):
        raise RuntimeError("Fixture roots must be inside this disposable checkout.")
    settings = local.read(anchor / "config/suite.json")
    if settings["qq"]["enabled"] or settings["model"]["enabled"] or (anchor / local.POINTER).exists():
        raise RuntimeError("The local update gate requires a fresh, unconfigured source installation.")
    with local.LifecycleLocks(anchor, home) as locks:
        exercise(repository, anchor, home, locks, whole=True)


def exercise(repository: Path, anchor: Path, home: Path, locks: local.LifecycleLocks, *, whole=False):
    runtime = local.WindowsRuntime(anchor, home, time.monotonic() + 3600)
    created = {}
    for directory in (anchor / "instances/llbot", anchor / "instances/astrbot/data", anchor / "instances/maibot", home / "social"):
        sentinel = directory / "qpet-update-personal-fixture.bin"
        if sentinel.exists():
            raise RuntimeError("An earlier personal fixture already occupies the disposable directory.")
        sentinel.parent.mkdir(parents=True, exist_ok=True)
        sentinel.write_bytes(b"Q-PET preserved private fixture\0" + os.urandom(64))
        created[sentinel] = sentinel.read_bytes()
    initial_settings = local.read(anchor / "config/suite.json")
    initial_program = local.read(home / "desktop/runtime.json") if whole else None
    expected_commit = git(repository, "rev-parse", "HEAD").stdout.decode().strip()
    generation_check = Path(os.environ["RUNNER_TEMP"]) / ("qpet-generation-" + uuid.uuid4().hex + ".ps1")
    generation_check.write_text(GENERATION_CHECK, encoding="utf-8")
    lock_check = generation_check.with_name(generation_check.stem + "-locks.ps1")
    lock_check.write_text(LIFECYCLE_LOCK_CHECK, encoding="utf-8")
    probe_logs = generation_check.with_name(generation_check.stem + "-logs")

    def verify_probe(command, proof):
        # Only these synthetic process/lock probes may print their diagnostics.
        # Keep their logs outside the reserved transaction directory, including
        # the first probe that runs before execute creates that directory.
        saved_directory, previous_number = runtime.log_directory, runtime.log_number
        runtime.log_directory = probe_logs
        try:
            runtime.run(command, "test_failed", 60, log=True)
        except local.LocalFailure:
            output = probe_logs / f"{runtime.log_number:02d}-test_failed.log"
            if runtime.log_number > previous_number and output.is_file():
                print("Synthetic Windows probe output:", flush=True)
                print(output.read_text("utf-8-sig", errors="replace")[-16000:], flush=True)
            raise
        finally:
            runtime.log_directory = saved_directory
        print(proof, flush=True)

    def verify_generation(selected, inactive=None, previous_desktop=0):
        command = [runtime.shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(generation_check),
                   "-SelectedRoot", str(selected)]
        if inactive is not None:
            command.extend(["-InactiveRoot", str(inactive)])
        if whole:
            expected = initial_program["assembly"] if selected == anchor else str(home / "builds" / ("whole-" + selected.parent.name) / "QPet.Panel.dll")
            command.extend(["-QPetHome", str(home), "-ExpectedPanel", expected, "-PreviousDesktopPid", str(previous_desktop)])
        verify_probe(command, "Actual backend executable paths match the selected generation.")

    def reviewed_candidate(value):
        value.source = repository
        value.report["toCommit"] = expected_commit
        value.whole = whole  # Internal CI dependency injection, never a CLI/API switch.
        return {"stage": {"status": "ready"}}

    start, panel = runtime.start, runtime.panel

    def verify_locks():
        verify_probe([runtime.shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(lock_check),
            "-OldRoot", str(anchor), "-TargetRoot", str(transaction.new)],
            "Actual Windows lifecycle FileShare.None locks reject both transaction generations.")

    def guarded_start(root, state):
        verify_locks()
        if whole:
            desktop = local.read(home / "desktop/runtime.json")
            environment = {key: value for key, value in os.environ.items() if key not in {"Q_PET_PROGRAM_UPDATE_TOKEN", "Q_PET_DATA_DIR"}}
            environment["Q_PET_HOME"] = str(home)
            blocked = subprocess.run([desktop["dotnet"], desktop["assembly"], "--url"], env=environment,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
            if blocked.returncode == 0:
                raise RuntimeError("A normal program start bypassed the durable update/recovery gate.")
        start(root, state)

    def guarded_panel(root, state):
        verify_locks()
        panel(root, state)
        if whole:
            if state.get("desktop") and not runtime.inspect(root).get("desktop"):
                raise RuntimeError("The updated desktop did not become an owned live process.")
            try:
                with local.exclusive(home / local.suite_program.LEASE_LOCK):
                    raise RuntimeError("A running panel/desktop did not exclude a program writer on Windows.")
            except local.LocalFailure as error:
                if error.code != "update_busy": raise

    try:
        # Real installed processes establish a meaningful stop/restart boundary;
        # both use the verified default configuration with QQ/model disabled.
        runtime.start(anchor, {"components": ["astrbot", "maibot"], "desktop": False})
        if whole:
            runtime.panel(anchor, {"components": ["astrbot", "maibot"], "desktop": True})
            if not runtime.inspect(anchor).get("desktop"):
                raise RuntimeError("The whole-suite gate must begin with a real running Electron desktop.")
        initial_desktop = local.read(home / "desktop-status.json")["pid"] if whole else 0
        verify_generation(anchor)
        transaction = local.Transaction(anchor, home, uuid.uuid4().hex, runtime, locks=locks)
        runtime.start, runtime.panel = guarded_start, guarded_panel
        transaction.execute(reviewed_candidate)
        report = local.read(anchor / local.REPORT)
        if report["status"] != "completed" or not report["activated"] or not report["healthVerified"] or not report["backupVerified"]:
            raise RuntimeError("The actual local update did not finish activation and health validation.")
        if local.active_root(anchor, home) != transaction.new:
            raise RuntimeError("The actual active pointer did not select the tested candidate.")
        # A healthy port and a new wrapper PID are insufficient: the wrapper
        # must not have followed the still-old activation pointer at startup.
        verify_generation(transaction.new, anchor, initial_desktop)
        if whole:
            updated_program = local.read(home / "desktop/runtime.json")
            if (updated_program["assembly"] == initial_program["assembly"]
                    or transaction.new not in Path(updated_program["dotnet"]).parents
                    or local.suite_program.current_owner(home) != transaction.job):
                raise RuntimeError("The activated runtime did not include the staged Q-PET build.")
        local.require_preserved(initial_settings, local.read(transaction.new / "config/suite.json"))
        for path, content in created.items():
            if path.read_bytes() != content:
                raise RuntimeError("Original private data changed during the transaction.")
            if path.is_relative_to(anchor) and (transaction.new / path.relative_to(anchor)).read_bytes() != content:
                raise RuntimeError("The activated candidate lost private data.")
        newer = transaction.new / "instances/maibot/qpet-post-update-fixture.bin"
        newer.write_bytes(b"new conversation after activation")
        shared = home / "social/qpet-post-update-fixture.bin"
        shared.write_bytes(b"new Q-PET history after activation")
        if whole:
            # Reuse the already built generations: fail after rollback changed
            # the actual program directory, then exercise real journal recovery.
            candidate_desktop = local.read(home / "desktop-status.json")["pid"]
            interrupted = local.Transaction(anchor, home, uuid.uuid4().hex, runtime, rollback=True, locks=locks)
            def fail_old_panel_once(root, state):
                runtime.panel = guarded_panel
                if root == anchor: raise local.LocalFailure("health_failed")
                guarded_panel(root, state)
            runtime.panel = fail_old_panel_once
            try:
                interrupted.execute()
            except local.LocalFailure as error:
                if error.code != "health_failed": raise
                interrupted.recover(error.code)
            else:
                raise RuntimeError("The rollback failure injection did not reach the actual program switch.")
            finally:
                runtime.panel = guarded_panel
            if local.active_root(anchor, home) != transaction.new or local.suite_program.current_owner(home) != transaction.job:
                raise RuntimeError("A failed real program switch did not restore the previous active program and components.")
            if not local.read(anchor / local.REPORT).get("autoRolledBack"):
                raise RuntimeError("The failure recovery lacked health-verified rollback evidence.")
            verify_generation(transaction.new, anchor, candidate_desktop)
        candidate_desktop = local.read(home / "desktop-status.json")["pid"] if whole else 0
        rollback = local.Transaction(anchor, home, uuid.uuid4().hex, runtime, rollback=True, locks=locks)
        rollback.execute()
        report = local.read(anchor / local.REPORT)
        if report["status"] != "rolled_back" or local.active_root(anchor, home) != anchor or not report["retainedNewerData"]:
            raise RuntimeError("The actual rollback did not restore the previous runtime.")
        verify_generation(anchor, transaction.new, candidate_desktop)
        if whole and (local.read(home / "desktop/runtime.json") != initial_program or local.suite_program.current_owner(home) != "legacy"):
            raise RuntimeError("Rollback did not restore the original Q-PET program.")
        if newer.read_bytes() != b"new conversation after activation" or shared.read_bytes() != b"new Q-PET history after activation":
            raise RuntimeError("Rollback discarded data created after activation.")
        print(json.dumps({"actualWindowsInstall": True, "isolatedRuntimeSmokes": 5,
            "activatedAndHealthVerified": True, "rollbackHealthVerified": True,
            "actualGenerationProcessesVerified": True,
            "actualWindowsLifecycleLocksVerified": True,
            "actualRunningDesktopVerified": whole, "actualProgramStartupGateVerified": whole,
            "actualDesktopProcessUpgradeAndRollbackVerified": whole,
            "actualProgramFailureRecoveryVerified": whole,
            "privateFilesPreserved": len(created), "newerDataRetained": True, "commit": expected_commit}))
    finally:
        try:
            active = local.active_root(anchor, home)
            runtime.stop_panel(active)
            runtime.stop(active)
        finally:
            generation_check.unlink(missing_ok=True)
            lock_check.unlink(missing_ok=True)
            shutil.rmtree(probe_logs, ignore_errors=True)


if __name__ == "__main__":
    main()
