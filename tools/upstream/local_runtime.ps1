[CmdletBinding()]
param([Parameter(Mandatory=$true)][ValidateSet('Inspect','Stop','Start','PanelStop','PanelStart')][string]$Action,
      [Parameter(Mandatory=$true)][string]$Root, [Parameter(Mandatory=$true)][string]$AnchorRoot,
      [Parameter(Mandatory=$true)][string]$QPetHome,
      [ValidatePattern('^(llbot|astrbot|maibot)?(,(llbot|astrbot|maibot))*$')][string]$Components = '',
      [switch]$Desktop)
$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSEdition -eq 'Desktop') { $env:PSModulePath = (Join-Path $PSHOME 'Modules') + ';' + $env:PSModulePath }
Import-Module (Join-Path $Root 'control/tools/suite/QPetSuite.psm1') -Force -DisableNameChecking
Assert-QPetSuiteWindows
$installation = Read-QPetSuiteJson (Join-Path $Root 'state/install.json')
if (!$installation -or $installation.root -ine [IO.Path]::GetFullPath($Root) -or
    $installation.qpetHome -ine [IO.Path]::GetFullPath($QPetHome)) { throw 'Invalid installed update runtime.' }
Set-QPetSuiteEnvironment $Root $installation
$env:Q_PET_HOME = $QPetHome
$env:Q_PET_SUITE_ROOT = $AnchorRoot
$desktopPath = Join-Path $QPetHome 'desktop'
$electron = Join-Path $desktopPath 'node_modules/electron/dist/electron.exe'
$runtime = Read-QPetSuiteJson (Join-Path $desktopPath 'runtime.json')

function Get-UpdateDesktop {
    $desktopState = Read-QPetSuiteJson (Join-Path $QPetHome 'desktop-status.json')
    if (!$desktopState -or !(Get-QPetSuiteProperty $desktopState 'pid')) { return $null }
    $candidate = Get-Process -Id ([int]$desktopState.pid) -ErrorAction SilentlyContinue
    if (!$candidate) { return $null }
    $command = Get-CimInstance Win32_Process -Filter ('ProcessId = ' + $candidate.Id) -ErrorAction Stop
    if ($candidate.Path -ine $electron -or !$command.CommandLine -or
        $command.CommandLine.IndexOf($desktopPath, [StringComparison]::OrdinalIgnoreCase) -lt 0) {
        # A reused PID is a stale stamp, never authority over another process.
        return $null
    }
    return $candidate
}

function Assert-UpdatePanel {
    if (!$runtime -or !$runtime.assembly -or !$runtime.dotnet -or
        !([IO.Path]::GetFullPath($runtime.assembly).StartsWith((Join-Path $QPetHome 'builds') + '\', [StringComparison]::OrdinalIgnoreCase)) -or
        [IO.Path]::GetFileName($runtime.assembly) -cne 'QPet.Panel.dll' -or
        !(Test-Path -LiteralPath $runtime.assembly -PathType Leaf) -or
        !(Test-Path -LiteralPath $runtime.dotnet -PathType Leaf)) { throw 'The bound Q-PET panel runtime is missing.' }
}

function Test-UpdateComponentRuntime {
    param([string]$Component, $Record, [object[]]$Processes)
    if (!$Record) { return $false }
    $entry = [string](Get-QPetSuiteProperty $installation.paths $Component)
    if (!$entry -or !$entry.StartsWith($Root.TrimEnd('\', '/') + '\', [StringComparison]::OrdinalIgnoreCase)) { return $false }
    $toolDirectory = Join-Path $Root ('runtime\uv-tools\' + $Component + '\')
    $byId = @{}
    foreach ($native in $Processes) { $byId[[string]$native.ProcessId] = $native }
    foreach ($native in $Processes) {
        $command = [string]$native.CommandLine
        $executable = [string]$native.ExecutablePath
        if (!($executable -ieq $entry -or ($command -and $command.IndexOf($entry, [StringComparison]::OrdinalIgnoreCase) -ge 0) -or
            ($Component -ne 'llbot' -and $executable -and $executable.StartsWith($toolDirectory, [StringComparison]::OrdinalIgnoreCase)))) { continue }
        $cursor = $native
        $seen = @{}
        while ($cursor -and !$seen.ContainsKey([string]$cursor.ProcessId)) {
            $seen[[string]$cursor.ProcessId] = $true
            if ([int]$cursor.ParentProcessId -eq [int]$Record.pid) { return $true }
            $cursor = $byId[[string]$cursor.ParentProcessId]
        }
    }
    return $false
}

switch ($Action) {
    'Inspect' {
        $records = Get-QPetSuiteProcessRecords $Root
        $running = @(@('llbot','astrbot','maibot') | Where-Object { Test-QPetSuiteOwnedProcess $Root $records[$_] })
        $ownedDesktop = Get-UpdateDesktop
        [pscustomobject]@{ components = @($running); desktop = [bool]$ownedDesktop } | ConvertTo-Json -Compress
    }
    'Stop' { Stop-QPetSuiteManaged $Root 'All' }
    'PanelStop' {
        Assert-UpdatePanel
        $ownedDesktop = Get-UpdateDesktop
        if ($ownedDesktop) {
            # A second same-installation Electron invocation asks app.quit to
            # flush its state. Never force-kill a desktop that is still saving.
            $handle = $ownedDesktop.Handle
            $started = $ownedDesktop.StartTime.ToUniversalTime().Ticks
            $arguments = (ConvertTo-QPetSuiteArgument $desktopPath) + ' --qpet-update-exit'
            $request = Start-Process -FilePath $electron -ArgumentList $arguments -WorkingDirectory $desktopPath -PassThru
            try {
                if (!$ownedDesktop.WaitForExit(20000)) { throw 'Desktop did not complete its graceful update exit.' }
                if (!$request.WaitForExit(5000)) { throw 'Desktop exit request is still running.' }
            } finally { $request.Dispose(); $ownedDesktop.Dispose() }
        }
        & $runtime.dotnet $runtime.assembly --stop-panel | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'The bound panel did not stop.' }
    }
    'Start' {
        $ids = @($Components -split ',' | Where-Object { $_ })
        foreach ($id in $ids) { Start-QPetSuiteManaged $Root $id }
        $deadline = [DateTime]::UtcNow.AddSeconds(100)
        while ($ids.Count -gt 0) {
            $records = Get-QPetSuiteProcessRecords $Root
            $ports = Get-QPetSuitePorts $Root
            $nativeProcesses = @(Get-CimInstance Win32_Process -ErrorAction Stop)
            $pending = @($ids | Where-Object {
                $port = switch ($_) { 'llbot' { $ports.llbotWeb }; 'astrbot' { $ports.astrbotWeb }; 'maibot' { $ports.maibotWeb } }
                !(Test-QPetSuiteOwnedProcess $Root $records[$_]) -or
                    !(Test-UpdateComponentRuntime $_ $records[$_] $nativeProcesses) -or !(Test-QPetSuitePort $port)
            })
            if (!$pending.Count) { break }
            if ([DateTime]::UtcNow -ge $deadline) { throw 'An activated managed runtime failed its health check.' }
            Start-Sleep -Milliseconds 300
        }
    }
    'PanelStart' {
        Assert-UpdatePanel
        $url = (& $runtime.dotnet $runtime.assembly --activate-build | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) { throw 'The bound panel did not become healthy.' }
        $uri = [uri]$url
        if ($uri.Scheme -ne 'http' -or $uri.Host -ne '127.0.0.1' -or $uri.PathAndQuery -ne '/') { throw 'Invalid local panel address.' }
        $status = Invoke-RestMethod -Uri ($url.TrimEnd('/') + '/api/suite') -Headers @{'X-Q-Pet'='panel'} -TimeoutSec 15
        if (!$status.installed -or $status.root -ine $Root) { throw 'The panel did not bind the activated runtime.' }
        if ($Desktop) {
            $requestedAt = [DateTime]::UtcNow
            $retainedIdentity = $null
            $retainedDesktop = Get-UpdateDesktop
            if ($retainedDesktop) {
                try { $retainedIdentity = @{ pid = $retainedDesktop.Id; started = $retainedDesktop.StartTime.ToUniversalTime().Ticks } }
                finally { $retainedDesktop.Dispose() }
            }
            Open-QPetSuiteDesktop
            $deadline = [DateTime]::UtcNow.AddSeconds(45)
            do {
                $ownedDesktop = $null
                $ready = $false
                try {
                    $ownedDesktop = Get-UpdateDesktop
                    $stamp = Read-QPetSuiteJson (Join-Path $QPetHome 'desktop-status.json')
                    if ($ownedDesktop -and $stamp -and [int]$stamp.pid -eq $ownedDesktop.Id -and
                        @('sprite', 'live2d', 'loading') -ccontains (Get-QPetSuiteProperty $stamp 'renderer')) {
                        $startedAt = $ownedDesktop.StartTime.ToUniversalTime()
                        # Recovery may reuse the exact healthy process after a
                        # graceful stop failed. A reused PID is a different start.
                        $boundary = $requestedAt
                        if ($retainedIdentity -and $retainedIdentity.pid -eq $ownedDesktop.Id -and $retainedIdentity.started -eq $startedAt.Ticks) {
                            $boundary = $startedAt
                        }
                        $reportedAt = [DateTimeOffset]::MinValue
                        if ([DateTimeOffset]::TryParse([string](Get-QPetSuiteProperty $stamp 'at'),
                            [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::AssumeUniversal, [ref]$reportedAt)) {
                            $ready = $reportedAt.UtcDateTime -ge $boundary.AddSeconds(-1) -and
                                $reportedAt.UtcDateTime -ge $startedAt.AddSeconds(-1) -and
                                $reportedAt.UtcDateTime -le [DateTime]::UtcNow.AddSeconds(1)
                        }
                    }
                } catch { $ready = $false }
                finally { if ($ownedDesktop) { $ownedDesktop.Dispose() } }
                if ($ready) { break }
                if ([DateTime]::UtcNow -ge $deadline) { throw 'The activated desktop did not report a fresh renderer startup.' }
                Start-Sleep -Milliseconds 250
            } while ($true)
        }
    }
}
