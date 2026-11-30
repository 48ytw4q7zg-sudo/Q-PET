[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Root,
      [Parameter(Mandatory=$true)][string]$QPetHome,
      [Parameter(Mandatory=$true)][ValidatePattern('^[a-f0-9]{40}$')][string]$SourceCommit,
      [switch]$Plan)
$ErrorActionPreference = 'Stop'
$source = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..')).TrimEnd('\','/')
Import-Module (Join-Path $PSScriptRoot 'suite/QPetProgram.psm1') -Force -DisableNameChecking
$Root = ConvertTo-QPetProgramAbsolute $Root
$QPetHome = ConvertTo-QPetProgramAbsolute $QPetHome
Assert-QPetProgramPlain $Root
Assert-QPetProgramPlain $QPetHome
$program = Join-Path $Root 'apps/qpet'
if ($Plan) {
    [pscustomobject]@{ schemaVersion=1; root=$Root; qpetHome=$QPetHome; programRoot=$program
        sourceCommit=$SourceCommit; modifiesPersonalHome=$false; startsProcesses=$false; changesShortcuts=$false }
    return
}
$installation = Read-QPetProgramJson (Join-Path $Root 'state/install.json')
if (!$installation -or $installation.schemaVersion -ne 1 -or $installation.root -ine $Root -or $installation.qpetHome -ine $QPetHome -or
    $installation.repository -ine $source -or $installation.repositoryCommit -cne $SourceCommit -or
    !(Get-QPetProgramField $installation 'localUpdateRoot') -or
    (Test-Path -LiteralPath (Join-Path $Root 'state/relocation-pending.json')) -or
    (Test-Path -LiteralPath $program) -or (Test-Path -LiteralPath (Join-Path $Root 'state/qpet-program.json'))) {
    throw 'Build into a fresh, owned candidate generation with the verified source commit.'
}
$controller = Join-Path $Root 'control/tools/suite/QPetSuite.psm1'
Assert-QPetProgramPlain $controller
Import-Module $controller -Force -DisableNameChecking
Assert-QPetSuiteWindows
# Runtime installers and all package caches stay inside this candidate. This
# script never invokes the home installer, writes a shortcut or starts a pet.
$dotnet = Install-QPetSuiteDotnet $Root
if (!$dotnet.StartsWith((Join-Path $Root 'runtime') + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'The candidate .NET host must belong to its private runtime.'
}
$installation.paths | Add-Member -NotePropertyName dotnet -NotePropertyValue $dotnet -Force
$version = (& $dotnet --version | Out-String).Trim()
if ($LASTEXITCODE -ne 0 -or $version -notmatch '^10\.0\.[0-9]+$') { throw 'The private .NET 10 SDK did not report a supported version.' }
$installation.runtimeVersions | Add-Member -NotePropertyName dotnet -NotePropertyValue $version -Force
Write-QPetSuiteJson (Join-Path $Root 'state/install.json') $installation
Set-QPetSuiteEnvironment $Root $installation
$staging = Join-Path $Root ('cache/qpet-program-' + [guid]::NewGuid().ToString('N'))
$panel = Join-Path $staging 'panel'; $desktop = Join-Path $staging 'desktop'
[void][IO.Directory]::CreateDirectory($desktop)
try {
    Invoke-QPetSuiteNative $dotnet @('publish', (Join-Path $source 'panel/QPet.Panel.csproj'), '-c', 'Release',
        '--no-self-contained', '-p:UseAppHost=false', '-o', $panel, '--nologo', '-v', 'quiet') | Out-Host
    foreach ($file in @('QPet.Panel.dll','QPet.Panel.deps.json','QPet.Panel.runtimeconfig.json','model/q-pet.moc3','www/desktop.mjs')) {
        if (!(Test-Path -LiteralPath (Join-Path $panel $file) -PathType Leaf)) { throw 'Candidate panel build is incomplete.' }
    }
    foreach ($file in @('package.json','package-lock.json','main.cjs','program-generation.cjs','preload.cjs','window-geometry.cjs','icon.png','icon.ico')) {
        Copy-Item -LiteralPath (Join-Path $source ('desktop/' + $file)) -Destination (Join-Path $desktop $file)
    }
    $node = [string]$installation.paths.node
    $npm = Join-Path (Split-Path -Parent $node) 'node_modules/npm/bin/npm-cli.js'
    if (!$node.StartsWith((Join-Path $Root 'runtime') + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase) -or
        !(Test-Path -LiteralPath $npm -PathType Leaf)) { throw 'The candidate private Node/npm runtime is missing.' }
    Push-Location -LiteralPath $desktop
    try {
        Invoke-QPetSuiteNative $node @($npm, 'ci', '--ignore-scripts', '--no-fund', '--no-audit') | Out-Host
        Invoke-QPetSuiteNative $node @((Join-Path $desktop 'node_modules/electron/install.js')) | Out-Host
    } finally { Pop-Location }
    $wanted = ([IO.File]::ReadAllText((Join-Path $desktop 'package.json')) | ConvertFrom-Json).dependencies.electron
    if (!(Test-Path -LiteralPath (Join-Path $desktop 'node_modules/electron/dist/electron.exe') -PathType Leaf) -or
        [IO.File]::ReadAllText((Join-Path $desktop 'node_modules/electron/dist/version')).Trim().TrimStart('v') -cne $wanted) {
        throw 'Candidate Electron runtime does not match the pinned desktop dependency.'
    }
    Write-QPetSuiteJson (Join-Path $desktop 'runtime.json') @{
        assembly=(Join-Path $program 'panel/QPet.Panel.dll'); dotnet=$dotnet; qpetHome=$QPetHome
        qpetProgramManifest=(Join-Path $Root 'state/qpet-program.json')
    }
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $program))
    [IO.Directory]::Move($staging, $program)
    $files = [ordered]@{}
    foreach ($file in @(Get-QPetProgramFiles $program | Sort-Object FullName)) {
        $relative = $file.FullName.Substring($program.Length + 1).Replace('\','/')
        [void](ConvertTo-QPetProgramRelative $program $relative)
        $files[$relative] = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    }
    Write-QPetSuiteJson (Join-Path $Root 'state/qpet-program.json') ([ordered]@{
        schemaVersion=1; sourceCommit=$SourceCommit; root=$Root; qpetHome=$QPetHome; programRoot=$program
        assembly='panel/QPet.Panel.dll'; desktop='desktop'; dotnet=$dotnet
        dotnetSha256=(Get-FileHash -LiteralPath $dotnet -Algorithm SHA256).Hash.ToLowerInvariant(); files=$files
    })
    $verified = Get-QPetProgram -Root $Root -QPetHome $QPetHome
    [pscustomobject]@{ schemaVersion=1; built=$true; sourceCommit=$verified.sourceCommit; programRoot=$verified.programRoot
        assembly=$verified.assembly; desktop=$verified.desktop; dotnet=$verified.dotnet; legacy=$false }
} finally {
    if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force }
}
