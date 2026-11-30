[CmdletBinding()]
param([Parameter(Mandatory=$true)][ValidateSet('Inspect','Stop','Start','PanelStop','PanelStart')][string]$Action,
      [Parameter(Mandatory=$true)][string]$Root, [Parameter(Mandatory=$true)][string]$AnchorRoot,
      [Parameter(Mandatory=$true)][string]$QPetHome,
      [ValidatePattern('^(llbot|astrbot|maibot)?(,(llbot|astrbot|maibot))*$')][string]$Components = '',
      [switch]$Desktop)
$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSEdition -eq 'Desktop') { $env:PSModulePath = (Join-Path $PSHOME 'Modules') + ';' + $env:PSModulePath }
Import-Module (Join-Path $Root 'control/tools/suite/QPetSuite.psm1') -Force -DisableNameChecking
# The worker carries the generation resolver so an original installation can
# still be stopped/recovered even when its retained controller predates it.
Import-Module (Join-Path $PSScriptRoot '../suite/QPetProgram.psm1') -Force -DisableNameChecking
Assert-QPetSuiteWindows
$installation = Read-QPetSuiteJson (Join-Path $Root 'state/install.json')
if (!$installation -or $installation.root -ine [IO.Path]::GetFullPath($Root) -or
    $installation.qpetHome -ine [IO.Path]::GetFullPath($QPetHome)) { throw 'Invalid installed update runtime.' }
Set-QPetSuiteEnvironment $Root $installation
$env:Q_PET_HOME = $QPetHome
$env:Q_PET_SUITE_ROOT = $AnchorRoot
$runtime = if ($Action -ne 'Stop') { Get-QPetProgram -Root $Root -QPetHome $QPetHome -MetadataOnly:($Action -in @('Inspect','PanelStop')) } else { $null }
$desktopPath = if ($runtime) { $runtime.desktop } else { $null }
$electron = if ($runtime) { $runtime.electron } else { $null }
$desktopState = Read-QPetSuiteJson (Join-Path $QPetHome 'desktop-status.json')

function Get-UpdateDesktop {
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
        [IO.Path]::GetFileName($runtime.assembly) -cne 'QPet.Panel.dll' -or
        !(Test-Path -LiteralPath $runtime.assembly -PathType Leaf) -or
        !(Test-Path -LiteralPath $runtime.dotnet -PathType Leaf)) { throw 'The verified Q-PET generation runtime is missing.' }
}

function Request-UpdateDesktopExit([int]$OwnedProcessId) {
    # Ask only top-level Electron windows of the already verified process to
    # close. Hidden-to-tray windows are included; their normal closed/quit path
    # flushes state. No new candidate executable and no force kill is used.
    if (!('QPetUpdateOwnedWindows' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class QPetUpdateOwnedWindows {
    private delegate bool WindowVisitor(IntPtr window, IntPtr state);
    [DllImport("user32.dll")] private static extern bool EnumWindows(WindowVisitor visitor, IntPtr state);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern int GetClassName(IntPtr window, StringBuilder name, int size);
    [DllImport("user32.dll", SetLastError=true)] private static extern bool PostMessage(IntPtr window, uint message, IntPtr first, IntPtr second);
    public static int RequestClose(int ownedProcess) {
        int sent=0;
        EnumWindows(delegate(IntPtr window, IntPtr state) {
            uint process; GetWindowThreadProcessId(window, out process);
            if (process != (uint)ownedProcess) return true;
            var name = new StringBuilder(256); GetClassName(window, name, name.Capacity);
            if (name.ToString().StartsWith("Chrome_WidgetWin_", StringComparison.Ordinal) &&
                PostMessage(window, 0x0010, IntPtr.Zero, IntPtr.Zero)) sent++;
            return true;
        }, IntPtr.Zero);
        return sent;
    }
}
'@
    }
    if ([QPetUpdateOwnedWindows]::RequestClose($OwnedProcessId) -lt 1) { throw 'No owned desktop window accepted a graceful close request.' }
}

function Stop-UpdatePanelPipe {
    $pattern = '(?:^|[\s"])' + [regex]::Escape($runtime.assembly) + '(?:[\s"]|$)'
    $owned = @()
    try {
        foreach ($native in @(Get-CimInstance Win32_Process -ErrorAction Stop)) {
            if ($native.ExecutablePath -ine $runtime.dotnet -or !$native.CommandLine -or
                $native.CommandLine -notmatch $pattern -or $native.CommandLine -notmatch '(?:^|\s)--serve(?:\s|$)') { continue }
            $process = Get-Process -Id ([int]$native.ProcessId) -ErrorAction SilentlyContinue
            if (!$process) { continue }
            $handle = $process.Handle
            if ($process.Path -ine $runtime.dotnet) { $process.Dispose(); continue }
            $owned += $process
        }
        if (!$owned.Count) { return }
        $data = if ($env:Q_PET_DATA_DIR) { ConvertTo-QPetProgramAbsolute $env:Q_PET_DATA_DIR } else { ConvertTo-QPetProgramAbsolute $QPetHome }
        Assert-QPetProgramPlain $data
        $sha = [Security.Cryptography.SHA256]::Create()
        try { $identity = [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($data.ToUpperInvariant()))).Replace('-', '').Substring(0,20) }
        finally { $sha.Dispose() }
        $pipe = [IO.Pipes.NamedPipeClientStream]::new('.', ('QPet.Codex.' + $identity), [IO.Pipes.PipeDirection]::InOut,
            [IO.Pipes.PipeOptions]::Asynchronous, [Security.Principal.TokenImpersonationLevel]::Anonymous)
        try {
            $pipe.Connect(2500)
            $command = [Text.Encoding]::ASCII.GetBytes("STOP`n")
            $pipe.Write($command, 0, $command.Length); $pipe.Flush()
            $reader = [IO.StreamReader]::new($pipe, [Text.Encoding]::UTF8)
            try {
                $reply = $reader.ReadLineAsync()
                if (!$reply.Wait(3000) -or $reply.Result -cne 'STOPPED') { throw 'The owned panel did not accept its graceful stop request.' }
            } finally { $reader.Dispose() }
        } catch {
            if (@($owned | Where-Object { !$_.HasExited }).Count) { throw }
        } finally { $pipe.Dispose() }
        foreach ($process in $owned) { if (!$process.WaitForExit(20000)) { throw 'The owned panel did not finish saving before exit.' } }
    } finally { foreach ($process in $owned) { $process.Dispose() } }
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
            $handle = $ownedDesktop.Handle
            try {
                Request-UpdateDesktopExit $ownedDesktop.Id
                if (!$ownedDesktop.WaitForExit(20000)) { throw 'Desktop did not complete its graceful update exit.' }
            } finally { $ownedDesktop.Dispose() }
        }
        Stop-UpdatePanelPipe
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
        if ($Desktop) { Open-QPetSuiteDesktop }
    }
}
