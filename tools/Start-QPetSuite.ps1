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
    $installation = Read-QPetSuiteJson (Join-Path $Root 'state/install.json')
    Set-QPetSuiteEnvironment $Root $installation
    $operationLock = Enter-QPetSuiteLock $Root
    if ($Component -eq 'All') { Open-QPetSuiteDesktop }
    Start-QPetSuiteManaged $Root $Component
    $status = Get-QPetSuiteStatus $Root
    if ($Json) { $status | ConvertTo-Json -Depth 10 -Compress }
    else { $status.components | Format-Table label, running, health, url -AutoSize }
} catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }
finally { if ($operationLock) { $operationLock.Dispose() } }
