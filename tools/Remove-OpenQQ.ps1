[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'Medium')]
param(
    [string]$OpenQqDir = (Join-Path $env:USERPROFILE 'QPet-Deploy\OpenQQ'),
    [switch]$CheckOnly
)

$ErrorActionPreference = 'Stop'

function Get-NormalizedPath {
    param([Parameter(Mandatory = $true)][string]$Value)
    return [IO.Path]::GetFullPath([Environment]::ExpandEnvironmentVariables($Value)).TrimEnd('\', '/')
}

function Test-SamePath {
    param([string]$First, [string]$Second)
    return [string]::Equals($First, $Second, [StringComparison]::OrdinalIgnoreCase)
}

function Test-PathInside {
    param([string]$Child, [string]$Parent)
    return (Test-SamePath $Child $Parent) -or $Child.StartsWith($Parent + '\', [StringComparison]::OrdinalIgnoreCase)
}

function Assert-NoDirectoryLinks {
    param([string]$Directory)
    # Refuse junctions/symlinks rather than following a path outside the selected installation.
    $pending = New-Object 'System.Collections.Generic.Queue[string]'
    $pending.Enqueue($Directory)
    while ($pending.Count -gt 0) {
        $current = $pending.Dequeue()
        $item = Get-Item -LiteralPath $current -Force
        if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw 'The OpenQQ directory contains a junction or symbolic link. Remove or inspect that link manually before cleanup.'
        }
        foreach ($child in Get-ChildItem -LiteralPath $current -Force) {
            if (($child.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
                throw 'The OpenQQ directory contains a junction or symbolic link. Remove or inspect that link manually before cleanup.'
            }
            if ($child.PSIsContainer) { $pending.Enqueue($child.FullName) }
        }
    }
}

try {
    if ($env:OS -ne 'Windows_NT') { throw 'OpenQQ cleanup is supported only on Windows.' }
    if ([string]::IsNullOrWhiteSpace($OpenQqDir)) { throw 'Specify the exact OpenQQ installation directory.' }
    $selected = Get-NormalizedPath $OpenQqDir
    $volumeRoot = ([IO.Path]::GetPathRoot($selected)).TrimEnd('\', '/')
    if (Test-SamePath $selected $volumeRoot) { throw 'Refusing to delete a drive root.' }

    $protected = @($env:USERPROFILE, $env:LOCALAPPDATA, $env:APPDATA, $env:ProgramFiles,
        ${env:ProgramFiles(x86)}, $env:SystemRoot, (Join-Path $env:USERPROFILE 'QPet-Deploy'),
        (Join-Path $env:LOCALAPPDATA 'Q-PET'), (Join-Path $PSScriptRoot '..'))
    foreach ($path in $protected) {
        if (!$path) { continue }
        $normalized = Get-NormalizedPath $path
        if (Test-PathInside $normalized $selected) {
            throw 'Refusing to delete a protected user, system, Q-PET, or parent directory. Select only the old OpenQQ folder.'
        }
    }

    $exists = Test-Path -LiteralPath $selected -PathType Container
    if ($exists) {
        foreach ($marker in @('openqq.cmd', 'src\main.mjs')) {
            if (!(Test-Path -LiteralPath (Join-Path $selected $marker) -PathType Leaf)) {
                throw 'The selected folder is not an identified OpenQQ release (openqq.cmd and src\main.mjs are required).'
            }
        }
        # Check ancestors too: a seemingly safe path may itself be reached through a junction.
        $ancestor = Get-Item -LiteralPath $selected -Force
        while ($ancestor) {
            if (($ancestor.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
                throw 'The selected OpenQQ path traverses a junction or symbolic link. Choose its real directory explicitly.'
            }
            $ancestor = $ancestor.Parent
        }
        Assert-NoDirectoryLinks $selected
    } elseif (Test-Path -LiteralPath $selected) {
        throw 'The selected OpenQQ path is not a directory.'
    }

    # Read-only process inspection. Never kill every node.exe or terminate the user's QQ.
    $processes = @(Get-CimInstance -ClassName Win32_Process -ErrorAction Stop)
    $blockers = @($processes | Where-Object {
        if ($_.Name -ieq 'QQ.exe') { return $true }
        if ($_.Name -notin @('node.exe', 'openqq-launch.exe')) { return $false }
        $command = [string]$_.CommandLine
        $executable = [string]$_.ExecutablePath
        return ($command.IndexOf($selected, [StringComparison]::OrdinalIgnoreCase) -ge 0) -or
            ($command.IndexOf('src\main.mjs', [StringComparison]::OrdinalIgnoreCase) -ge 0) -or
            ($command.IndexOf('src/main.mjs', [StringComparison]::OrdinalIgnoreCase) -ge 0) -or
            ($executable -and (Test-PathInside $executable $selected))
    })
    # If a node process cannot be inspected, do not guess that it is safe to remove loaded files.
    $unreadableNode = @($processes | Where-Object { $_.Name -ieq 'node.exe' -and [string]::IsNullOrWhiteSpace([string]$_.CommandLine) })

    $environmentNames = @('OPENQQ_URL', 'OPENQQ_TOKEN', 'OPENQQ_CONFIG', 'OPENQQ_DATA_DIR',
        'OPENQQ_QQ_ROOT', 'OPENQQ_WEB_PORT', 'OPENQQ_WEB_HOST', 'OPENQQ_WEB_ALLOW_HOSTS', 'OPENQQ_QQ_NO_SANDBOX')
    $presentEnvironment = @()
    $externalLocations = @()
    $machineEnvironment = @()
    foreach ($name in $environmentNames) {
        foreach ($scope in @('User', 'Process', 'Machine')) {
            $value = [Environment]::GetEnvironmentVariable($name, $scope)
            if ([string]::IsNullOrWhiteSpace($value)) { continue }
            if ($scope -eq 'Machine') { $machineEnvironment += $name }
            else { $presentEnvironment += [pscustomobject]@{ Name = $name; Scope = $scope } }
            if ($name -in @('OPENQQ_DATA_DIR', 'OPENQQ_CONFIG')) {
                # Only display a path, never a token, auth object, or file content.
                if ([IO.Path]::IsPathRooted($value)) {
                    $resolved = Get-NormalizedPath $value
                    if (!(Test-PathInside $resolved $selected)) {
                        $externalLocations += [pscustomobject]@{ Name = $name; Scope = $scope; Path = $resolved }
                    }
                } else {
                    $externalLocations += [pscustomobject]@{ Name = $name; Scope = $scope; Path = '(relative path; inspect its original launch working directory)' }
                }
            }
        }
    }

    $startupLink = Join-Path ([Environment]::GetFolderPath('Startup')) 'OpenQQ.lnk'
    $removeLink = $false
    if (Test-Path -LiteralPath $startupLink -PathType Leaf) {
        $shell = New-Object -ComObject WScript.Shell
        try {
            $link = $shell.CreateShortcut($startupLink)
            try {
                $expected = Get-NormalizedPath (Join-Path $selected 'openqq.cmd')
                $actual = if ($link.TargetPath) { Get-NormalizedPath $link.TargetPath } else { '' }
                $removeLink = Test-SamePath $expected $actual
            } finally { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($link) }
        } finally { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($shell) }
        if (!$removeLink) { Write-Warning 'OpenQQ.lnk points elsewhere and will be kept. Inspect that shortcut manually.' }
    }

    Write-Host ('Selected OpenQQ directory: ' + $selected)
    Write-Host ('Directory exists: ' + $exists)
    Write-Host ('Matching current-user startup shortcut: ' + $removeLink)
    if ($presentEnvironment.Count -gt 0) { $presentEnvironment | Sort-Object Name, Scope | Format-Table -AutoSize | Out-Host }
    if ($externalLocations.Count -gt 0) {
        Write-Warning 'OpenQQ also points to external config/data. These locations are NOT deleted by this script. Record these paths before removing environment variables.'
        $externalLocations | Sort-Object Name, Scope, Path -Unique | Format-Table -AutoSize | Out-Host
    }
    if ($machineEnvironment.Count -gt 0) {
        Write-Warning ('Machine-wide OpenQQ environment settings are preserved: ' + (($machineEnvironment | Sort-Object -Unique) -join ', '))
    }
    if ($blockers.Count -gt 0) {
        $blockers | Select-Object Name, ProcessId | Format-Table -AutoSize | Out-Host
        Write-Warning 'Exit the old OpenQQ console with Ctrl+C, then exit QQ from its tray menu. No process was stopped.'
    }
    if ($unreadableNode.Count -gt 0) { Write-Warning 'At least one node.exe command line is not readable. Close the old OpenQQ instance and resolve process ownership before cleanup.' }
    if ($CheckOnly) {
        Write-Host 'Read-only check finished. No files, shortcuts, or environment settings were changed.'
        if ($blockers.Count -gt 0 -or $unreadableNode.Count -gt 0) { exit 2 }
        exit 0
    }
    if ($blockers.Count -gt 0 -or $unreadableNode.Count -gt 0) { throw 'Cleanup blocked by running or unidentifiable processes. Run -CheckOnly after closing them normally.' }

    if ($exists -and $PSCmdlet.ShouldProcess($selected, 'Permanently delete this OpenQQ installation and its local config, logs and data WITHOUT a backup')) {
        Remove-Item -LiteralPath $selected -Recurse -Force
    }
    if ($removeLink -and $PSCmdlet.ShouldProcess($startupLink, 'Delete this OpenQQ startup shortcut')) {
        Remove-Item -LiteralPath $startupLink -Force
    }
    foreach ($entry in $presentEnvironment) {
        if ($PSCmdlet.ShouldProcess(($entry.Scope + ':' + $entry.Name), 'Remove this OpenQQ-only environment setting')) {
            [Environment]::SetEnvironmentVariable($entry.Name, $null, $entry.Scope)
        }
    }
    if ($WhatIfPreference) { Write-Host 'Preview finished. Nothing was deleted.' }
    else {
        Write-Host 'Selected OpenQQ cleanup completed without a backup. QQ installation, Q-PET memories, model credentials and other applications were not selected for deletion.'
        if ($externalLocations.Count -gt 0) { Write-Warning 'External OpenQQ data/config locations listed above still need separate, explicit inspection and cleanup.' }
        Write-Host 'In Q-PET, clear the old saved OneBot token before configuring the new LLBot connection. Q_PET_ONEBOT_TOKEN is deliberately not removed here.'
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
