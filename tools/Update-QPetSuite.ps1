[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Root,
      [Parameter(Mandatory=$true)][string]$QPetHome,
      [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{32}$')][string]$JobId,
      [switch]$Rollback,
      [ValidateSet('stable','advanced')][string]$PreviewChannel,
      [ValidatePattern('^[0-9a-f]{32}$')][string]$PreviewId,
      [ValidatePattern('^[0-9a-f]{64}$')][string]$PreviewDigest,
      [switch]$ConfirmAdvanced)
$ErrorActionPreference = 'Stop'
# A desktop launched from PowerShell 7 can inherit its module search path.
# Prefer the current Windows PowerShell modules for every updater child.
if ($PSVersionTable.PSEdition -eq 'Desktop') { $env:PSModulePath = (Join-Path $PSHOME 'Modules') + ';' + $env:PSModulePath }
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Import-Module (Join-Path $PSScriptRoot 'suite/QPetSuite.psm1') -Force -DisableNameChecking
try {
    Assert-QPetSuiteWindows
    $anchor = Get-QPetSuiteAnchorRoot $Root
    $active = Resolve-QPetSuiteRoot $anchor
    $installed = Read-QPetSuiteJson (Join-Path $active 'state/install.json')
    $homePath = [IO.Path]::GetFullPath($QPetHome).TrimEnd('\', '/')
    if (!$installed -or $installed.root -ine $active -or $installed.qpetHome -ine $homePath) {
        throw 'The updater requires the current installed suite and its bound Q-PET home.'
    }
    $python = [string](Get-QPetSuiteProperty $installed.paths 'python')
    if (!$python -or !$python.StartsWith($active + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase) -or
        !(Test-Path -LiteralPath $python -PathType Leaf)) { throw 'The private updater Python runtime is missing.' }
    Set-QPetSuiteEnvironment $active $installed
    $env:Q_PET_SUITE_ROOT = $anchor
    $arguments = @((Join-Path $PSScriptRoot 'upstream/local_update.py'), '--root', $anchor,
        '--qpet-home', $homePath, '--job-id', $JobId)
    if ($Rollback) { $arguments += '--rollback' }
    if ($PreviewChannel) { $arguments += @('--preview-channel', $PreviewChannel) }
    if ($PreviewId) { $arguments += @('--preview-id', $PreviewId) }
    if ($PreviewDigest) { $arguments += @('--preview-digest', $PreviewDigest) }
    if ($ConfirmAdvanced) { $arguments += '--confirm-advanced' }
    & $python @arguments
    exit $LASTEXITCODE
} catch {
    # The machine-readable worker report is the only public diagnostic channel.
    [Console]::Error.WriteLine('Q-PET local update could not start; inspect the bounded update status in Integrated components.')
    exit 1
}
