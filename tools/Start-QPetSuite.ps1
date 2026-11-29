[CmdletBinding()]
param([string]$Root, [ValidateSet('All', 'llbot', 'astrbot', 'maibot')][string]$Component = 'All', [switch]$Json)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Import-Module (Join-Path $PSScriptRoot 'suite\QPetSuite.psm1') -Force -DisableNameChecking
$operationLock = $null
try {
    $Root = Resolve-QPetSuiteRoot $Root
    Assert-QPetSuiteWindows
    if (!(Test-Path -LiteralPath (Join-Path $Root 'state\install.json') -PathType Leaf)) { throw 'Run Install-QPetSuite.ps1 first.' }
    $operationLock = Enter-QPetSuiteLock $Root
    Start-QPetSuiteManaged $Root $Component
    if ($Component -eq 'All') { Open-QPetSuiteDesktop }
    $status = Get-QPetSuiteStatus $Root
    if ($Json) { $status | ConvertTo-Json -Depth 10 -Compress }
    else { $status.components | Format-Table label, running, health, url -AutoSize }
} catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }
finally { if ($operationLock) { $operationLock.Dispose() } }
