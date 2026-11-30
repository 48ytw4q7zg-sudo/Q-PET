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
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import local_update as local
from upstream_lib import git


GENERATION_CHECK = r"""
param([string]$SelectedRoot, [string]$InactiveRoot, [string]$QPetHome, [string]$Resolver, [switch]$WithPanel)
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
if ($WithPanel) {
    Import-Module $Resolver -Force -DisableNameChecking
    $program = Get-QPetProgram -Root $SelectedRoot -QPetHome $QPetHome
    $panelPattern = '(?:^|[\s"])' + [regex]::Escape($program.assembly) + '(?:[\s"]|$)'
    $panels = @($processes | Where-Object {
        $_.ExecutablePath -ieq $program.dotnet -and $_.CommandLine -match $panelPattern -and $_.CommandLine -match '(?:^|\s)--serve(?:\s|$)'
    })
    if ($panels.Count -ne 1) { throw 'The selected generation does not own exactly one actual panel DLL/private dotnet process.' }
    if ($inactive) {
        $previousProgram = Get-QPetProgram -Root $InactiveRoot -QPetHome $QPetHome
        $inactivePattern = '(?:^|[\s"])' + [regex]::Escape($previousProgram.assembly) + '(?:[\s"]|$)'
        if (@($processes | Where-Object { $_.ExecutablePath -ieq $previousProgram.dotnet -and
            $_.CommandLine -match $inactivePattern -and $_.CommandLine -match '(?:^|\s)--serve(?:\s|$)' }).Count) {
            throw 'The inactive generation still has a panel process.'
        }
    }
}
Write-Output 'Actual backend and requested panel executable paths match the selected generation.'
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
        exercise(repository, anchor, home, locks)


def exercise(repository: Path, anchor: Path, home: Path, locks: local.LifecycleLocks):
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
    # Exercise same-schema private extensions through the real configure and
    # restart boundary, not only through the Python file-copy fixtures.
    initial_settings["futurePrivateUpdateFixture"] = {"nested": [1, {"keep": "unknown-field"}]}
    initial_settings["model"]["futurePrivateUpdateFixture"] = {"keep": True}
    local.atomic(anchor / "config/suite.json", initial_settings)
    retained_runtime = (home / "desktop/runtime.json").read_bytes()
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

    def verify_generation(selected, inactive=None, with_panel=False):
        command = [runtime.shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(generation_check),
                   "-SelectedRoot", str(selected), "-QPetHome", str(home),
                   "-Resolver", str(repository / "tools/suite/QPetProgram.psm1")]
        if inactive is not None:
            command.extend(["-InactiveRoot", str(inactive)])
        if with_panel:
            command.append("-WithPanel")
        verify_probe(command, "Actual backend and requested panel executable paths match the selected generation.")

    def reviewed_candidate(value):
        value.source = repository
        value.report["toCommit"] = expected_commit
        return {"stage": {"status": "ready"}}

    start, panel = runtime.start, runtime.panel

    def verify_locks():
        verify_probe([runtime.shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(lock_check),
            "-OldRoot", str(anchor), "-TargetRoot", str(transaction.new)],
            "Actual Windows lifecycle FileShare.None locks reject both transaction generations.")

    def guarded_start(root, state):
        verify_locks()
        start(root, state)

    def guarded_panel(root, state):
        verify_locks()
        panel(root, state)

    try:
        # Real installed processes establish a meaningful stop/restart boundary;
        # both use the verified default configuration with QQ/model disabled.
        runtime.start(anchor, {"components": ["astrbot", "maibot"], "desktop": False})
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
        verify_generation(transaction.new, anchor, with_panel=True)
        selected_program = local.program_runtime(transaction.new, home, anchor)
        if (selected_program["legacy"] or selected_program["sourceCommit"] != expected_commit
                or (home / "desktop/runtime.json").read_bytes() != retained_runtime):
            raise RuntimeError("The whole-program update changed the retained entry or selected an unverified program.")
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
        rollback = local.Transaction(anchor, home, uuid.uuid4().hex, runtime, rollback=True, locks=locks)
        rollback.execute()
        report = local.read(anchor / local.REPORT)
        if report["status"] != "rolled_back" or local.active_root(anchor, home) != anchor or not report["retainedNewerData"]:
            raise RuntimeError("The actual rollback did not restore the previous runtime.")
        verify_generation(anchor, transaction.new, with_panel=True)
        if ((home / "desktop/runtime.json").read_bytes() != retained_runtime
                or not local.program_runtime(anchor, home, anchor)["legacy"]
                or not Path(selected_program["assembly"]).is_file()):
            raise RuntimeError("Rollback changed the original entry or discarded the retained program generation.")
        if newer.read_bytes() != b"new conversation after activation" or shared.read_bytes() != b"new Q-PET history after activation":
            raise RuntimeError("Rollback discarded data created after activation.")
        print(json.dumps({"actualWindowsInstall": True, "isolatedRuntimeSmokes": 5,
            "activatedAndHealthVerified": True, "rollbackHealthVerified": True,
            "actualGenerationProcessesVerified": True,
            "actualProgramGenerationProcessesVerified": True, "stablePersonalHomeAndEntryVerified": True,
            "actualWindowsLifecycleLocksVerified": True,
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
