[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Import-Module (Join-Path $PSScriptRoot '../QPetProgram.psm1') -Force -DisableNameChecking
$temporary = Join-Path ([IO.Path]::GetTempPath()) ('qpet-program-contract-' + [guid]::NewGuid().ToString('N'))
$homePath = Join-Path $temporary 'home'
$anchor = Join-Path $temporary 'suite'
$generation = 'a' * 32; $commit = 'b' * 40
$candidate = Join-Path $anchor ('updates/' + $generation + '/suite')
$program = Join-Path $candidate 'apps/qpet'
$manifestFile = Join-Path $candidate 'state/qpet-program.json'
$dotnet = Join-Path $candidate 'runtime/dotnet/10.0.100/dotnet.exe'
$assembly = Join-Path $program 'panel/QPet.Panel.dll'
$desktop = Join-Path $program 'desktop'
$count = 0
function Put-Text([string]$Path, [string]$Value) {
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $Path))
    [IO.File]::WriteAllText($Path, $Value, [Text.UTF8Encoding]::new($false))
}
function Put-Json([string]$Path, $Value) { Put-Text $Path ($Value | ConvertTo-Json -Depth 32) }
function Digest([string]$Path) { (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() }
function Check([bool]$Passes, [string]$Message) {
    if (!$Passes) { throw $Message }
    $script:count++; Write-Host "PASS $Message"
}
function Reject([scriptblock]$Action, [string]$Message) {
    $rejected = $false
    try { & $Action | Out-Null } catch { $rejected = $true }
    Check $rejected $Message
}
try {
    $legacyAssembly = Join-Path $homePath 'builds/retained/QPet.Panel.dll'
    $legacyDotnet = Join-Path $temporary 'system-dotnet/dotnet.exe'
    Put-Text $legacyAssembly 'retained panel'; Put-Text $legacyDotnet 'retained host'
    Put-Json (Join-Path $homePath 'desktop/runtime.json') @{ assembly=$legacyAssembly; dotnet=$legacyDotnet; qpetHome=$homePath }
    Put-Text (Join-Path $homePath 'social/settings.json') 'private API and QQ fixture'
    Put-Text (Join-Path $homePath 'desktop-profile/Preferences') 'private desktop preference fixture'
    Put-Text (Join-Path $homePath 'custom-live2d/model3.json') 'private model fixture'
    Put-Json (Join-Path $anchor 'state/install.json') @{ schemaVersion=1; root=$anchor; qpetHome=$homePath }
    $before = @{}
    foreach ($file in Get-ChildItem -LiteralPath $homePath -Recurse -File) { $before[$file.FullName] = Digest $file.FullName }
    $legacy = Get-QPetProgram -Root $anchor -QPetHome $homePath
    Check ($legacy.legacy -and $legacy.assembly -eq $legacyAssembly) 'original anchor resolves the retained program read-only'
    $buildPlan = & (Join-Path $PSScriptRoot '../../Build-QPetProgram.ps1') -Root $candidate -QPetHome $homePath -SourceCommit $commit -Plan
    Check (!$buildPlan.modifiesPersonalHome -and !$buildPlan.startsProcesses -and !$buildPlan.changesShortcuts -and
        $buildPlan.programRoot -eq $program -and !(Test-Path -LiteralPath $candidate)) 'program build plan is read-only and places products in the candidate'
    Put-Json (Join-Path $candidate 'state/install.json') @{ schemaVersion=1; root=$candidate; qpetHome=$homePath; localUpdateRoot=$anchor; repositoryCommit=$commit }
    Reject { Get-QPetProgram -Root $candidate -QPetHome $homePath } 'candidate without manifest cannot use the retained program'
    Put-Text $dotnet 'candidate private host'
    $files = [ordered]@{}
    foreach ($relative in @('panel/QPet.Panel.dll','panel/QPet.Panel.deps.json','panel/QPet.Panel.runtimeconfig.json',
        'desktop/package.json','desktop/main.cjs','desktop/program-generation.cjs','desktop/preload.cjs','desktop/window-geometry.cjs',
        'desktop/node_modules/electron/dist/electron.exe')) {
        $file = Join-Path $program $relative
        Put-Text $file ('candidate ' + $relative); $files[$relative] = Digest $file
    }
    Put-Json (Join-Path $desktop 'runtime.json') @{ assembly=$assembly; dotnet=$dotnet; qpetHome=$homePath; qpetProgramManifest=$manifestFile }
    $files['desktop/runtime.json'] = Digest (Join-Path $desktop 'runtime.json')
    $manifest = [ordered]@{ schemaVersion=1; sourceCommit=$commit; root=$candidate; qpetHome=$homePath; programRoot=$program
        assembly='panel/QPet.Panel.dll'; desktop='desktop'; dotnet=$dotnet; dotnetSha256=(Digest $dotnet); files=$files }
    Put-Json $manifestFile $manifest
    $selected = Get-QPetProgram -Root $candidate -QPetHome $homePath
    Check (!$selected.legacy -and $selected.assembly -eq $assembly -and $selected.dotnet -eq $dotnet -and $selected.desktop -eq $desktop) 'exact-root worker resolves all program executables from one candidate'
    Check ($selected.qpetHome -eq $homePath -and $selected.sourceCommit -eq $commit) 'candidate identity keeps stable home and source SHA'
    Check ((Get-QPetProgram -Root $anchor -QPetHome $homePath).assembly -eq $legacyAssembly) 'unpublished build leaves the old exact-root startup unchanged'
    Put-Text $assembly 'changed DLL'
    Reject { Get-QPetProgram -Root $candidate -QPetHome $homePath } 'changed panel bytes fail before process startup'
    Put-Text $assembly 'candidate panel/QPet.Panel.dll'
    Put-Text $dotnet 'changed host'
    Reject { Get-QPetProgram -Root $candidate -QPetHome $homePath } 'changed private host bytes fail before process startup'
    Put-Text $dotnet 'candidate private host'
    Put-Text (Join-Path $program 'unreviewed.dll') 'extra code'
    Reject { Get-QPetProgram -Root $candidate -QPetHome $homePath } 'unlisted program files fail closed'
    Remove-Item -LiteralPath (Join-Path $program 'unreviewed.dll')
    $manifest.sourceCommit = 'c' * 40; Put-Json $manifestFile $manifest
    Reject { Get-QPetProgram -Root $candidate -QPetHome $homePath } 'manifest commit must match install commit'
    $manifest.sourceCommit = $commit; $manifest.dotnet = $legacyDotnet; Put-Json $manifestFile $manifest
    Reject { Get-QPetProgram -Root $candidate -QPetHome $homePath } 'candidate cannot execute a host from another installation'
    $manifest.dotnet = $dotnet; $manifest.schemaVersion = 2; Put-Json $manifestFile $manifest
    Reject { Get-QPetProgram -Root $candidate -QPetHome $homePath } 'future manifest schema is not treated as compatible'
    $manifest.schemaVersion = 1; $files['../escape.dll'] = '0' * 64; Put-Json $manifestFile $manifest
    Reject { Get-QPetProgram -Root $candidate -QPetHome $homePath } 'manifest inventory cannot escape program root'
    $files.Remove('../escape.dll'); Put-Json $manifestFile $manifest
    Check ((Get-QPetProgram -Root $candidate -QPetHome $homePath).assembly -eq $assembly) 'restored verified candidate is usable after failed checks'
    Check ((Get-QPetProgram -Root $anchor -QPetHome $homePath).legacy) 'rollback exact-root startup restores the retained program'
    Check (Test-Path -LiteralPath $assembly -PathType Leaf) 'rollback does not remove the newer program'
    foreach ($file in $before.Keys) { Check ((Digest $file) -ceq $before[$file]) ('personal home remains byte-identical: ' + $file.Substring($homePath.Length + 1)) }
    Write-Host "Program generation PowerShell checks passed: $count assertions."
} finally {
    if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary -Recurse -Force }
}
