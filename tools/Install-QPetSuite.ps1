[CmdletBinding()]
param([string]$Root, [string]$QPetHome, [ValidateSet('Vendor','Release')][string]$SourceMode = 'Release', [switch]$Plan, [switch]$SkipQPet, [switch]$NoStart)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Import-Module (Join-Path $PSScriptRoot 'suite\QPetSuite.psm1') -Force -DisableNameChecking
$operationLock = $null
$sourceRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))

function Get-ComponentMarker {
    param([string]$Id)
    return Read-QPetSuiteJson (Join-Path $Root ('state\installed-' + $Id + '.json'))
}

function Set-ComponentMarker {
    param([string]$Id, $Spec)
    Write-QPetSuiteJson (Join-Path $Root ('state\installed-' + $Id + '.json')) @{
        version = $Spec.version; sha256 = $Spec.artifact.sha256; installedAt = [DateTime]::UtcNow.ToString('o')
    }
}

function Install-Llbot {
    param($Spec)
    $target = Join-Path $Root ('apps\llbot\' + $Spec.version)
    $entry = Join-Path $target $Spec.entryPoint
    $marker = Get-ComponentMarker 'llbot'
    if ($marker -and $marker.sha256 -eq $Spec.artifact.sha256 -and (Test-Path -LiteralPath $entry -PathType Leaf)) { return $entry }
    if (Test-Path -LiteralPath $target) { throw 'An unverified LLBot directory already exists at the managed version path. Inspect it before reinstalling.' }
    $archive = Get-QPetSuiteDownload $Root $Spec.artifact.url $Spec.artifact.filename $Spec.artifact.sha256
    $staging = Join-Path $Root ('cache\llbot-' + [guid]::NewGuid().ToString('N'))
    try {
        Expand-QPetSuiteZip $archive $staging
        if (!(Test-Path -LiteralPath (Join-Path $staging $Spec.entryPoint) -PathType Leaf) -or
            !(Test-Path -LiteralPath (Join-Path $staging 'bin\llbot\llbot.js') -PathType Leaf)) { throw 'Unexpected LLBot Desktop archive layout.' }
        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $target))
        [IO.Directory]::Move($staging, $target)
        Set-ComponentMarker 'llbot' $Spec
    } finally { if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force } }
    return $entry
}

function Install-PythonComponent {
    param([string]$Id, $Spec, [string]$Uv, [string[]]$Additional = @())
    $entry = Join-Path $Root ('runtime\bin\' + $Id + '.exe')
    $marker = Get-ComponentMarker $Id
    if ($marker -and $marker.sha256 -eq $Spec.artifact.sha256 -and (Test-Path -LiteralPath $entry -PathType Leaf)) { return $entry }
    $wheel = Get-QPetSuiteDownload $Root $Spec.artifact.url $Spec.artifact.filename $Spec.artifact.sha256
    $arguments = @('tool', 'install', '--force', '--python', $Spec.python)
    foreach ($requirement in $Additional) { $arguments += @('--with', $requirement) }
    $arguments += $wheel
    Invoke-QPetSuiteNative $Uv $arguments | Out-Host
    if (!(Test-Path -LiteralPath $entry -PathType Leaf)) { throw "$Id did not create its expected executable." }
    Set-ComponentMarker $Id $Spec
    return $entry
}

function Install-LlbotPlugin {
    param([string]$Id, $Spec, [string]$Llbot, [string]$Python, [string]$Node)
    $core = Join-Path (Split-Path -Parent $Llbot) 'bin\llbot'
    $target = Join-Path (Join-Path $core 'data\plugins') $Spec.pluginDirectory
    $packagePath = Join-Path $target 'package.json'
    $marker = Get-ComponentMarker $Id
    if ($marker -and $marker.sha256 -eq $Spec.artifact.sha256 -and (Test-Path -LiteralPath $packagePath)) {
        $existing = Read-QPetSuiteJson $packagePath
        if ($existing.name -eq $Spec.package -and $existing.version -eq $Spec.version) { return }
    }
    if (Test-Path -LiteralPath $target) { throw "The managed $Id plugin directory was changed or is incomplete. Inspect it before replacing it." }
    $archive = Get-QPetSuiteDownload $Root $Spec.artifact.url $Spec.artifact.filename $Spec.artifact.sha256
    $staging = Join-Path $Root ('cache\plugin-' + [guid]::NewGuid().ToString('N'))
    $dependencyStage = Join-Path $Root ('cache\npm-' + [guid]::NewGuid().ToString('N'))
    try {
        Invoke-QPetSuiteNative $Python @((Join-Path $PSScriptRoot 'suite\extract_archive.py'), $archive, $staging) | Out-Host
        $packageRoot = Join-Path $staging $Spec.archiveRoot
        $package = Read-QPetSuiteJson (Join-Path $packageRoot 'package.json')
        if (!$package -or $package.name -cne $Spec.package -or $package.version -cne $Spec.version) { throw "The $Id archive does not match its locked package name/version." }
        # The upstream host resolves these singleton libraries from its own runtime.
        # Installing another copy can break Cordis injection and plugin identity.
        $shared = @('@luckylillia-dev/plugin-sdk', '@luckylillia/plugin-sdk', 'cordis', 'cosmokit', 'schemastery',
            '@standard-schema/spec', '@satorijs/element', '@satorijs/protocol')
        $dependencies = @{}
        $optional = @{}
        foreach ($section in @('dependencies', 'optionalDependencies')) {
            $values = Get-QPetSuiteProperty $package $section
            if ($values) {
                foreach ($property in $values.PSObject.Properties) {
                    if ($property.Name -in $shared) { continue }
                    if ($section -eq 'dependencies') { $dependencies[$property.Name] = $property.Value }
                    else { $optional[$property.Name] = $property.Value }
                }
            }
        }
        if ($dependencies.Count -gt 0 -or $optional.Count -gt 0) {
            Write-QPetSuiteJson (Join-Path $dependencyStage 'package.json') @{
                name = 'qpet-suite-plugin-dependencies'; version = '1.0.0'; private = $true
                dependencies = $dependencies; optionalDependencies = $optional
            }
            $npm = Join-Path (Split-Path -Parent $Node) 'node_modules\npm\bin\npm-cli.js'
            Invoke-QPetSuiteNative $Node @($npm, 'install', '--prefix', $dependencyStage, '--omit=dev', '--ignore-scripts', '--legacy-peer-deps', '--no-audit', '--no-fund') | Out-Host
            $modules = Join-Path $dependencyStage 'node_modules'
            if (Test-Path -LiteralPath $modules) { [IO.Directory]::Move($modules, (Join-Path $packageRoot 'node_modules')) }
        }
        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $target))
        [IO.Directory]::Move($packageRoot, $target)
        Set-ComponentMarker $Id $Spec
    } finally {
        foreach ($temporary in @($staging, $dependencyStage)) {
            if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary -Recurse -Force }
        }
    }
}

function Install-MaiAdapter {
    param($Spec, [string]$Instance)
    $target = Join-Path (Join-Path $Instance 'plugins') $Spec.pluginDirectory
    $marker = Get-ComponentMarker 'maiOneBot'
    if ($marker -and $marker.sha256 -eq $Spec.artifact.sha256 -and (Test-Path -LiteralPath (Join-Path $target '_manifest.json'))) { return }
    if (Test-Path -LiteralPath $target) { throw 'The MaiBot OneBot adapter directory already exists without the expected installation marker.' }
    $archive = Get-QPetSuiteDownload $Root $Spec.artifact.url $Spec.artifact.filename $Spec.artifact.sha256
    $staging = Join-Path $Root ('cache\mai-adapter-' + [guid]::NewGuid().ToString('N'))
    try {
        Expand-QPetSuiteZip $archive $staging
        $packageRoot = Join-Path $staging $Spec.archiveRoot
        if (!(Test-Path -LiteralPath (Join-Path $packageRoot '_manifest.json'))) { throw 'The MaiBot adapter archive is missing its manifest.' }
        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $target))
        [IO.Directory]::Move($packageRoot, $target)
        Set-ComponentMarker 'maiOneBot' $Spec
    } finally { if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force } }
}

function Copy-SuiteController {
    $controller = Join-Path $Root 'control'
    $destinationTools = Join-Path $controller 'tools'
    [void][IO.Directory]::CreateDirectory($destinationTools)
    foreach ($name in @('Install-QPetSuite.ps1', 'Start-QPetSuite.ps1', 'Stop-QPetSuite.ps1', 'Get-QPetSuiteStatus.ps1', 'Set-QPetSuiteStartup.ps1')) {
        $source = Join-Path $PSScriptRoot $name
        $destination = Join-Path $destinationTools $name
        if ([IO.Path]::GetFullPath($source) -ine [IO.Path]::GetFullPath($destination)) { Copy-Item -LiteralPath $source -Destination $destination -Force }
    }
    foreach ($directory in @('tools\suite', 'deploy', 'third_party')) {
        $source = Join-Path $sourceRoot $directory
        $destination = Join-Path $controller $directory
        if ((Test-Path -LiteralPath $source) -and [IO.Path]::GetFullPath($source) -ine [IO.Path]::GetFullPath($destination)) {
            [void][IO.Directory]::CreateDirectory($destination)
            Get-ChildItem -LiteralPath $source -Force | Copy-Item -Destination $destination -Recurse -Force
        }
    }
    foreach ($name in @('Start-QPetSuite.cmd')) {
        $source = Join-Path $sourceRoot $name
        $destination = Join-Path $controller $name
        if ([IO.Path]::GetFullPath($source) -ine [IO.Path]::GetFullPath($destination)) { Copy-Item -LiteralPath $source -Destination $destination -Force }
    }
}

try {
    $Root = Resolve-QPetSuiteRoot $Root
    $manifest = Get-QPetSuiteManifest
    if ($Plan) {
        [pscustomobject]@{
            schemaVersion = 1; mode = 'plan'; root = $Root; modifiesFiles = $false; performsDownloads = $false
            components = @('llbot', 'astrbot', 'maibot', 'ntqq', 'onebot11', 'maiOneBot') | ForEach-Object {
                $spec = Get-QPetSuiteProperty $manifest.components $_
                [pscustomobject]@{ id = $_; version = $spec.version; sha256 = $spec.artifact.sha256 }
            }
            prerequisites = @('Official QQ client and user login', 'Valid LLBot Auth Token', 'A configured model provider')
            runtimes = @('Local uv/Python', 'Compatible existing or local Node 24 LTS', 'Compatible existing or local .NET 10 SDK')
            qpet = !$SkipQPet; startAfterInstall = !$NoStart
        } | ConvertTo-Json -Depth 10
        exit 0
    }
    Assert-QPetSuiteWindows
    if (!$SkipQPet -and !(Test-Path -LiteralPath (Join-Path $sourceRoot 'panel\QPet.Panel.csproj') -PathType Leaf)) {
        throw 'Run this installer from the complete Q-PET source checkout. For installed component-only repair, use -SkipQPet.'
    }
    Initialize-QPetSuiteRoot $Root
    $operationLock = Enter-QPetSuiteLock $Root
    $previous = Read-QPetSuiteJson (Join-Path $Root 'state\install.json')
    if ($previous) {
        $status = Get-QPetSuiteStatus $Root
        if (@($status.components | Where-Object { $_.running -or $_.portListening }).Count -gt 0) {
            throw 'Stop the managed components and resolve any unmanaged port listeners before reinstalling the suite.'
        }
    }
    foreach ($directory in @('apps', 'instances', 'runtime', 'state', 'logs', 'cache', 'config')) {
        [void][IO.Directory]::CreateDirectory((Join-Path $Root $directory))
    }
    Set-QPetSuiteEnvironment $Root $null
    Write-Host 'Preparing isolated runtimes. Existing QQ, model credentials and chat histories are not deleted.'
    $uv = Install-QPetSuiteUv $Root $manifest
    $node = Install-QPetSuiteNode $Root
    $dotnet = if (!$SkipQPet) { Install-QPetSuiteDotnet $Root } else { $null }
    $paths = [ordered]@{ uv = $uv; node = $node; dotnet = $dotnet }
    Set-QPetSuiteEnvironment $Root ([pscustomobject]@{ paths = [pscustomobject]$paths })
    Invoke-QPetSuiteNative $uv @('python', 'install', '3.12', '3.13') | Out-Host
    $python = (& $uv python find '3.13' | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $python -PathType Leaf)) { throw 'The managed Python 3.13 runtime was not found.' }
    $paths.python = $python

    $paths.llbot = Install-Llbot $manifest.components.llbot
    $paths.astrbot = Install-PythonComponent 'astrbot' $manifest.components.astrbot $uv
    $paths.maibot = Install-PythonComponent 'maibot' $manifest.components.maibot $uv @($manifest.components.maiOneBot.pythonDependencies)
    $paths.astrbotInstance = Join-Path $Root 'instances\astrbot'
    $paths.maibotInstance = Join-Path $Root 'instances\maibot'
    [void][IO.Directory]::CreateDirectory($paths.astrbotInstance)
    [void][IO.Directory]::CreateDirectory($paths.maibotInstance)
    if (!(Test-Path -LiteralPath (Join-Path $paths.astrbotInstance 'data\cmd_config.json'))) {
        Push-Location -LiteralPath $paths.astrbotInstance
        try { Invoke-QPetSuiteNative $paths.astrbot @('init', '--yes') | Out-Host } finally { Pop-Location }
    }
    if (!(Test-Path -LiteralPath (Join-Path $paths.maibotInstance 'config\bot_config.toml')) -or
        !(Test-Path -LiteralPath (Join-Path $paths.maibotInstance 'config\model_config.toml'))) {
        Invoke-QPetSuiteNative $paths.maibot @('init', '--directory', $paths.maibotInstance) | Out-Host
    }
    Install-MaiAdapter $manifest.components.maiOneBot $paths.maibotInstance
    Install-LlbotPlugin 'ntqq' $manifest.components.ntqq $paths.llbot $python $node
    Install-LlbotPlugin 'onebot11' $manifest.components.onebot11 $paths.llbot $python $node
    Copy-SuiteController
    $versions = [ordered]@{}
    foreach ($id in @('llbot', 'astrbot', 'maibot', 'ntqq', 'onebot11', 'maiOneBot')) { $versions[$id] = (Get-QPetSuiteProperty $manifest.components $id).version }
    $runtimeVersions = [ordered]@{ node = (& $node --version | Out-String).Trim(); uv = (& $uv --version | Out-String).Trim() }
    if ($dotnet) { $runtimeVersions.dotnet = (& $dotnet --version | Out-String).Trim() }
    $installation = [ordered]@{ schemaVersion = 1; root = $Root; installedAt = [DateTime]::UtcNow.ToString('o')
        paths = $paths; versions = $versions; runtimeVersions = $runtimeVersions }
    Invoke-QPetSuiteNative $python @((Join-Path $Root 'control\tools\suite\configure.py'), '--root', $Root, 'init') | Out-Host
    Assert-QPetSuiteInitialized $Root
    Write-QPetSuiteJson (Join-Path $Root 'state\install.json') $installation
    [Environment]::SetEnvironmentVariable('Q_PET_SUITE_ROOT', $Root, 'User')
    $env:Q_PET_SUITE_ROOT = $Root
    $qpetData = if ([string]::IsNullOrWhiteSpace($QPetHome)) { Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Q-PET' } else { [IO.Path]::GetFullPath($QPetHome) }
    Write-QPetSuiteJson (Join-Path $qpetData 'suite-location.json') @{ root = $Root }
    if (!$SkipQPet) {
        $qpetInstaller = Join-Path $PSScriptRoot 'Install-Codex.ps1'
        if (!(Test-Path -LiteralPath $qpetInstaller -PathType Leaf)) { throw 'Q-PET source is missing. Run the installer from a complete Q-PET checkout, or use -SkipQPet for component-only repair.' }
        & $qpetInstaller -Standalone -Desktop -Agent proxy -QPetHome $qpetData
    }
    Write-Host ''
    Write-Host 'The suite is installed. Open Q-PET > Integrated components to configure its QQ scopes and model.'
    Write-Host ('Runtime directory: ' + $Root)
    Write-Host 'LLBot Auth Token, QQ account login and upstream first-run terms still require your own input.'
    $operationLock.Dispose(); $operationLock = $null
    if (!$NoStart) { & (Join-Path $Root 'control\tools\Start-QPetSuite.ps1') -Root $Root }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally { if ($operationLock) { $operationLock.Dispose() } }
