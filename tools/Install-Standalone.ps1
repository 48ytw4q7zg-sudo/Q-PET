[CmdletBinding()]
param([ValidateSet('pi','codex','proxy')][string]$Agent='pi',[switch]$StartOnLogin,[string]$CubismCore)
$ErrorActionPreference='Stop'
& (Join-Path $PSScriptRoot 'Install-Codex.ps1') -Standalone -Desktop -Agent $Agent -StartOnLogin:$StartOnLogin -CubismCore $CubismCore
& (Join-Path $PSScriptRoot 'Install-Desktop.ps1') -Launch
