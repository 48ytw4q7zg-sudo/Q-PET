[CmdletBinding()]
param([string]$Root, [ValidateSet('All', 'llbot', 'astrbot', 'maibot')][string]$Component = 'All', [switch]$Json)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Import-Module (Join-Path $PSScriptRoot 'suite\QPetSuite.psm1') -Force -DisableNameChecking
$operationLock = $null
try {
    $Root = Resolve-QPetSuiteRoot $Root
    Assert-QPetSuiteWindows
    if (!(Test-Path -LiteralPath (Join-Path $Root 'state\install.json') -PathType Leaf)) { throw 'The suite has not been installed at this location.' }
    $operationLock = Enter-QPetSuiteLock $Root
    Stop-QPetSuiteManaged $Root $Component
    $status = Get-QPetSuiteStatus $Root
    if ($Json) { $status | ConvertTo-Json -Depth 10 -Compress }
    else { $status.components | Format-Table label, running, health -AutoSize }
} catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }
finally { if ($operationLock) { $operationLock.Dispose() } }
