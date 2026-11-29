[CmdletBinding()]
param([string]$Root, [switch]$Json)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Import-Module (Join-Path $PSScriptRoot 'suite\QPetSuite.psm1') -Force -DisableNameChecking
try {
    $Root = Resolve-QPetSuiteRoot $Root
    $status = Get-QPetSuiteStatus $Root
    if ($Json) { $status | ConvertTo-Json -Depth 10 -Compress }
    else {
        Write-Host ('Suite directory: ' + $Root)
        $status.components | Format-Table label, installed, running, port, portListening, health, url -AutoSize
    }
} catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }
