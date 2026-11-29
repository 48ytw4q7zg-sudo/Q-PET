[CmdletBinding()]
param([string]$Root, [switch]$Json)
$ErrorActionPreference = 'Stop'
# Compatibility entry: this is now a read-only suite status check.
# It never creates deployment folders or starts/installs software.
$arguments = @{}
if ($Root) { $arguments.Root = $Root }
if ($Json) { $arguments.Json = $true }
& (Join-Path $PSScriptRoot 'Get-QPetSuiteStatus.ps1') @arguments
