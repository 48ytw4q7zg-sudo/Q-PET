[CmdletBinding()]
param([string]$Root, [switch]$Disable, [switch]$Json)
$ErrorActionPreference = 'Stop'
# Compatibility entry: one managed suite shortcut replaces the old OpenQQ helper.
# Existing CLIProxyAPI and unrelated startup entries remain the user's responsibility.
$arguments = @{}
if ($Root) { $arguments.Root = $Root }
if ($Disable) { $arguments.Disable = $true }
if ($Json) { $arguments.Json = $true }
& (Join-Path $PSScriptRoot 'Set-QPetSuiteStartup.ps1') @arguments
