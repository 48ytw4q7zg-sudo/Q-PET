[CmdletBinding()]
param([string]$Root, [string]$QPetHome, [ValidateSet('Vendor','Release')][string]$SourceMode = 'Vendor', [switch]$Plan, [switch]$SkipQPet, [switch]$NoStart, [switch]$NoBind, [switch]$StageQPet)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Import-Module (Join-Path $PSScriptRoot 'suite\QPetSuite.psm1') -Force -DisableNameChecking
Import-Module (Join-Path $PSScriptRoot 'suite\QPetSourceBuild.psm1') -Force -DisableNameChecking
$operationLock = $null
$sourceRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$vendorDirectories = @('llbot-core', 'llbot-ntqq', 'llbot-onebot11', 'astrbot', 'maibot', 'maibot-onebot')

function Get-SuiteInstallPlanDiagnostics {
    param([string]$SuiteRoot, [string]$DesktopHome)
    $missing = @()
    if ($SourceMode -eq 'Vendor') {
        $missing += @($vendorDirectories | ForEach-Object {
            $relative = 'vendor/' + $_
            if (!(Test-Path -LiteralPath (Join-Path $sourceRoot $relative) -PathType Container)) { $relative }
        })
    }
    if (!$SkipQPet -and !(Test-Path -LiteralPath (Join-Path $sourceRoot 'panel/QPet.Panel.csproj') -PathType Leaf)) {
        $missing += 'panel/QPet.Panel.csproj'
    }
    $recordPresent = Test-Path -LiteralPath (Join-Path $SuiteRoot 'state/install.json') -PathType Leaf
    $homePresent = Test-Path -LiteralPath $DesktopHome -PathType Container
    $externalData = $false
    $invalidDataPath = $false
    if (!$StageQPet -and ![string]::IsNullOrWhiteSpace($env:Q_PET_DATA_DIR)) {
        try {
            $current = [IO.Path]::GetFullPath($env:Q_PET_DATA_DIR).TrimEnd([char[]]@('/', '\'))
            $expected = [IO.Path]::GetFullPath($DesktopHome).TrimEnd([char[]]@('/', '\'))
            $comparison = if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) {
                [StringComparison]::OrdinalIgnoreCase
            } else { [StringComparison]::Ordinal }
            $externalData = ![string]::Equals($current, $expected, $comparison)
        } catch { $invalidDataPath = $true }
    }
    $warnings = @()
    if ($recordPresent -or $homePresent) { $warnings += 'existing-installation-or-home-review-before-install' }
    if ($externalData) { $warnings += 'external-data-directory-not-supported-by-whole-suite-update' }
    if ($invalidDataPath) { $warnings += 'invalid-data-directory-setting' }
    if ($missing.Count) { $warnings += 'incomplete-source-checkout' }
    [pscustomobject]@{
        missingSourcePaths = $missing
        existingSuiteInstallRecord = [bool]$recordPresent
        existingQPetHome = [bool]$homePresent
        externalDataDirectoryConfigured = [bool]$externalData
        warnings = $warnings
    }
}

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
    param([string]$Id, $Spec, [string]$Uv, [string[]]$Additional = @(), [string]$LocalWheel, [string]$BuildId)
    $entry = Join-Path $Root ('runtime\bin\' + $Id + '.exe')
    $marker = Get-ComponentMarker $Id
    $digest = if ($LocalWheel) { (Get-FileHash -LiteralPath $LocalWheel -Algorithm SHA256).Hash.ToLowerInvariant() } else { $Spec.artifact.sha256 }
    if ($marker -and $marker.sha256 -eq $digest -and (Get-QPetSuiteProperty $marker 'buildId' '') -ceq $BuildId -and
        (Test-Path -LiteralPath $entry -PathType Leaf) -and (Test-QPetSuitePythonComponentRuntime $Root $Id $Spec.python)) { return $entry }
    [void](Assert-QPetSuiteGeneratedPath $Root ('runtime/uv-tools/' + $Id))
    $wheel = if ($LocalWheel) { $LocalWheel } else { Get-QPetSuiteDownload $Root $Spec.artifact.url $Spec.artifact.filename $Spec.artifact.sha256 }
    $arguments = @('tool', 'install', '--force', '--python', $Spec.python, '--reinstall-package', $Id)
    if ($LocalWheel -and $Id -eq 'maibot') { $arguments += @('--reinstall-package', 'maibot-dashboard') }
    foreach ($requirement in $Additional) { $arguments += @('--with', $requirement) }
    $arguments += $wheel
    Invoke-QPetSuiteNative $Uv $arguments | Out-Host
    if (!(Test-Path -LiteralPath $entry -PathType Leaf)) { throw "$Id did not create its expected executable." }
    if (!(Test-QPetSuitePythonComponentRuntime $Root $Id $Spec.python)) { throw ($Id + ' did not install the exact pinned Python environment.') }
    Write-QPetSuiteJson (Join-Path $Root ('state/installed-' + $Id + '.json')) @{
        version = $Spec.version; python = $Spec.python; sha256 = $digest; sourceMode = $SourceMode; buildId = $BuildId; installedAt = [DateTime]::UtcNow.ToString('o')
    }
    return $entry
}

function Install-VendorLlbot {
    param($Build, $Spec)
    $target = Join-Path $Root ('apps/llbot/' + $Spec.version + '-' + $Build.buildId.Substring(0, 20))
    $core = Join-Path $target 'bin/llbot'
    $markerPath = Join-Path $target 'source-build.json'
    $deploymentHashes = Join-Path $target 'artifacts.sha256.json'
    $marker = Read-QPetSuiteJson $markerPath
    if (Test-Path -LiteralPath $target) {
        if (!$marker -or $marker.buildId -cne $Build.buildId -or !(Test-Path -LiteralPath (Join-Path $core 'llbot.js'))) {
            throw 'The source LLBot target exists without a complete matching build record.'
        }
        Invoke-QPetSuiteNative $paths.python @((Join-Path $PSScriptRoot 'suite/source_build.py'), 'verify', $core, $deploymentHashes) | Out-Host
    } else {
        $stage = Join-Path $Root ('cache/deploy-llbot-' + [guid]::NewGuid().ToString('N'))
        try {
            Copy-QPetSuiteBuildTree $Build.artifacts.llbot (Join-Path $stage 'bin/llbot')
            Invoke-QPetSuiteNative $paths.python @((Join-Path $PSScriptRoot 'suite/source_build.py'), 'manifest', (Join-Path $stage 'bin/llbot'), (Join-Path $stage 'artifacts.sha256.json')) | Out-Host
            Write-QPetSuiteJson (Join-Path $stage 'source-build.json') @{ buildId = $Build.buildId; sourceMode = 'Vendor'; sources = $Build.sources }
            [void][IO.Directory]::CreateDirectory((Split-Path -Parent $target))
            [IO.Directory]::Move($stage, $target)
        } finally { if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force } }
    }
    foreach ($id in @('llbot', 'ntqq', 'onebot11')) {
        Write-QPetSuiteJson (Join-Path $Root ('state/installed-' + $id + '.json')) @{
            version = (Get-QPetSuiteProperty $manifest.components $id).version; sourceMode = 'Vendor'; buildId = $Build.buildId
            sourceSha256 = (Get-QPetSuiteProperty $Build.sources $id).sha256; installedAt = [DateTime]::UtcNow.ToString('o')
        }
    }
    return (Join-Path $core 'llbot.js')
}

function Install-VendorMaiAdapter {
    param($Build, $Spec, [string]$Instance)
    $target = Join-Path (Join-Path $Instance 'plugins') $Spec.pluginDirectory
    $marker = Get-ComponentMarker 'maiOneBot'
    if ((Test-Path -LiteralPath $target) -and !$marker) { throw 'Unmanaged MaiBot adapter directory already exists; it will not be overwritten.' }
    # Overlay the vendored code only. Plugin-created data/config files that are
    # absent from the source snapshot stay in their existing instance directory.
    Copy-QPetSuiteBuildTree $Build.artifacts.maiOneBot $target
    Write-QPetSuiteJson (Join-Path $Root 'state/installed-maiOneBot.json') @{
        version = $Spec.version; sourceMode = 'Vendor'; buildId = $Build.buildId
        sourceSha256 = $Build.sources.maiOneBot.sha256; installedAt = [DateTime]::UtcNow.ToString('o')
    }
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


try {
    # A candidate installation must not publish a user environment variable,
    # desktop shortcut, running process, or suite binding before validation.
    if ($NoBind -and !$StageQPet -and (!$SkipQPet -or !$NoStart)) { throw '-NoBind requires -SkipQPet and -NoStart.' }
    if ($StageQPet -and (!$NoBind -or !$NoStart -or $SkipQPet)) { throw 'Q-PET program staging requires -NoBind and -NoStart.' }
    if ([string]::IsNullOrWhiteSpace($Root)) { $Root = Join-Path $sourceRoot '.runtime/suite' }
    $Root = Resolve-QPetSuiteRoot $Root -IgnoreActivation:$NoBind
    $qpetData = if ([string]::IsNullOrWhiteSpace($QPetHome)) { Join-Path $sourceRoot '.runtime/qpet' } else { [IO.Path]::GetFullPath($QPetHome) }
    $env:Q_PET_HOME = $qpetData
    $manifest = Get-QPetSuiteManifest
    if ($Plan) {
        [pscustomobject]@{
            schemaVersion = 1; mode = 'plan'; root = $Root; qpetHome = $qpetData; sourceMode = $SourceMode; modifiesFiles = $false; performsDownloads = $false
            components = @('llbot', 'astrbot', 'maibot', 'ntqq', 'onebot11', 'maiOneBot') | ForEach-Object {
                $spec = Get-QPetSuiteProperty $manifest.components $_
                [pscustomobject]@{ id = $_; version = $spec.version; sourceCommit = $spec.sourceCommit
                    source = $(if ($SourceMode -eq 'Vendor') { 'vendored-source' } else { 'official-release' }) }
            }
            prerequisites = @('A configured model provider for live chat')
            optionalQQPrerequisites = @('Official QQ client and user login', 'Valid LLBot Auth Token')
            diagnostics = Get-SuiteInstallPlanDiagnostics $Root $qpetData
            toolchain = Get-QPetSuiteToolchain $manifest
            runtimes = @('Pinned private uv/Python', 'Pinned private Node 24 LTS', 'Pinned private .NET 10 SDK',
                'Pinned MinGit for plugin installation', 'Pinned FFmpeg and ffprobe for media', 'Pinned Yarn, pnpm and Bun in Vendor mode')
            qpet = !$SkipQPet; startAfterInstall = !$NoStart; stagesQPet = [bool]$StageQPet
            publishesQPet = (!$SkipQPet -and !$StageQPet); bindsUserHome = !$NoBind
            programRoot = $(if ($StageQPet) { Join-Path $Root 'qpet-program' } else { $qpetData })
        } | ConvertTo-Json -Depth 10
        exit 0
    }
    Assert-QPetSuiteWindows
    if ($SourceMode -eq 'Vendor') {
        foreach ($directory in @('llbot-core', 'llbot-ntqq', 'llbot-onebot11', 'astrbot', 'maibot', 'maibot-onebot')) {
            if (!(Test-Path -LiteralPath (Join-Path $sourceRoot ('vendor/' + $directory)) -PathType Container)) {
                throw ('Missing vendored source: ' + $directory + '. Run the installer from the complete Q-PET repository.')
            }
        }
    }
    if (!$SkipQPet -and !(Test-Path -LiteralPath (Join-Path $sourceRoot 'panel\QPet.Panel.csproj') -PathType Leaf)) {
        throw 'Run this installer from the complete Q-PET source checkout. For installed component-only repair, use -SkipQPet.'
    }
    Initialize-QPetSuiteRoot $Root
    $operationLock = Enter-QPetSuiteLock $Root
    $previous = Read-QPetSuiteJson (Join-Path $Root 'state\install.json')
    $relocation = Get-QPetSuiteRelocation $Root $previous
    if ($previous) {
        $status = Get-QPetSuiteStatus $Root
        if (@($status.components | Where-Object { $_.running -or $_.portListening }).Count -gt 0) {
            throw 'Stop the managed components and resolve any unmanaged port listeners before reinstalling the suite.'
        }
        Assert-QPetSuiteNoDetachedComponent $Root $previous @('llbot', 'astrbot', 'maibot')
        if ($relocation -and (Get-QPetSuiteProperty $previous 'root')) {
            # This is an identity query only: never stop/delete the original
            # installation when the user copied a project to another folder.
            Assert-QPetSuiteNoDetachedComponent $previous.root $previous @('llbot', 'astrbot', 'maibot')
        }
    }
    if ($relocation) {
        Write-Host 'Repairing the moved suite. Generated Python environments will be rebuilt; instance settings and histories stay in this folder.'
        Reset-QPetSuiteRelocatedPython $Root $relocation
    }
    foreach ($directory in @('apps', 'instances', 'runtime', 'state', 'logs', 'cache', 'config')) {
        [void][IO.Directory]::CreateDirectory((Join-Path $Root $directory))
    }
    Set-QPetSuiteEnvironment $Root $null
    Write-Host 'Preparing isolated runtimes. Existing QQ, model credentials and chat histories are not deleted.'
    $uv = Install-QPetSuiteUv $Root $manifest
    $node = Install-QPetSuiteNode $Root $manifest
    $dotnet = if (!$SkipQPet) { Install-QPetSuiteDotnet $Root $manifest } else { $null }
    $git = Install-QPetSuiteGit $Root $manifest
    $media = Install-QPetSuiteFfmpeg $Root $manifest
    $paths = [ordered]@{ uv = $uv; node = $node; dotnet = $dotnet
        git = $git; ffmpeg = $media.ffmpeg; ffprobe = $media.ffprobe }
    Set-QPetSuiteEnvironment $Root ([pscustomobject]@{ paths = [pscustomobject]$paths })
    if ($env:GITHUB_ACTIONS -ceq 'true' -and ![string]::IsNullOrWhiteSpace($env:GITHUB_ENV)) {
        # GitHub starts a new process for every subsequent verification step.
        # Carry the managed-interpreter bytecode policy across those processes
        # without altering the independently trusted suite workflow file.
        if ([string]::IsNullOrWhiteSpace($env:RUNNER_TEMP)) { throw 'The CI bytecode policy requires the runner temporary directory.' }
        $runnerTemp = [IO.Path]::GetFullPath($env:RUNNER_TEMP).TrimEnd([char[]]@('/', '\')) + [IO.Path]::DirectorySeparatorChar
        $runnerEnvironment = [IO.Path]::GetFullPath($env:GITHUB_ENV)
        if (!$runnerEnvironment.StartsWith($runnerTemp, [StringComparison]::OrdinalIgnoreCase) -or
            !(Test-Path -LiteralPath $runnerEnvironment -PathType Leaf)) { throw 'The CI environment file is outside the runner temporary directory or missing.' }
        [void](Assert-QPetSuiteGeneratedPath $runnerTemp $runnerEnvironment.Substring($runnerTemp.Length) -SkipChildren)
        [IO.File]::AppendAllText($runnerEnvironment, "`nPYTHONDONTWRITEBYTECODE=1`n", [Text.UTF8Encoding]::new($false))
    }
    $runtimeVersions = Get-QPetSuiteInstalledToolchainVersions ([pscustomobject]$paths) $manifest
    $pythons = Install-QPetSuitePython $Root $uv $manifest -Reinstall:([bool]$relocation)
    $python = $pythons.maibot
    $paths.python = $python

    $sourceBuild = $null
    if ($SourceMode -eq 'Vendor') {
        $sourceBuild = Build-QPetSuiteSources $Root $sourceRoot ([pscustomobject]$paths) $manifest
        $paths.llbot = Install-VendorLlbot $sourceBuild $manifest.components.llbot
        $paths.llbotExecutable = $node
        $paths.llbotWorkingDirectory = Join-Path $Root 'instances/llbot'
        $paths.llbotPlugins = Join-Path (Split-Path -Parent $paths.llbot) 'data/plugins'
        [void][IO.Directory]::CreateDirectory($paths.llbotWorkingDirectory)
        $paths.astrbot = Install-QPetSuiteFrozenPythonComponent -Root $Root -Repository $sourceRoot -Id 'astrbot' `
            -Spec $manifest.components.astrbot -Uv $uv -UvVersion $manifest.bootstrap.uv.version -Python $python `
            -LocalWheel $sourceBuild.artifacts.astrbotWheel -BuildId $sourceBuild.buildId -Dependencies $sourceBuild.pythonDependencies
        $paths.maibot = Install-QPetSuiteFrozenPythonComponent -Root $Root -Repository $sourceRoot -Id 'maibot' `
            -Spec $manifest.components.maibot -Uv $uv -UvVersion $manifest.bootstrap.uv.version -Python $python `
            -LocalWheel $sourceBuild.artifacts.maibotWheel -DashboardWheel $sourceBuild.artifacts.maibotDashboardWheel `
            -BuildId $sourceBuild.buildId -Dependencies $sourceBuild.pythonDependencies
    } else {
        $paths.llbot = Install-Llbot $manifest.components.llbot
        $paths.llbotWorkingDirectory = Join-Path (Split-Path -Parent $paths.llbot) 'bin/llbot'
        $paths.astrbot = Install-PythonComponent 'astrbot' $manifest.components.astrbot $uv
        $paths.maibot = Install-PythonComponent 'maibot' $manifest.components.maibot $uv @($manifest.components.maiOneBot.pythonDependencies)
    }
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
    if ($SourceMode -eq 'Vendor') {
        Install-VendorMaiAdapter $sourceBuild $manifest.components.maiOneBot $paths.maibotInstance
        $bridges = Install-QPetSuiteBridges $Root $sourceRoot
        $paths.maibotBridge = $bridges.maibotBridge
        $paths.astrbotBridge = $bridges.astrbotBridge
    }
    else {
        Install-MaiAdapter $manifest.components.maiOneBot $paths.maibotInstance
        Install-LlbotPlugin 'ntqq' $manifest.components.ntqq $paths.llbot $python $node
        Install-LlbotPlugin 'onebot11' $manifest.components.onebot11 $paths.llbot $python $node
    }
    Copy-QPetSuiteController $Root $sourceRoot
    $versions = [ordered]@{}
    foreach ($id in @('llbot', 'astrbot', 'maibot', 'ntqq', 'onebot11', 'maiOneBot')) { $versions[$id] = (Get-QPetSuiteProperty $manifest.components $id).version }
    $runtimeVersions.astrbotPython = (Invoke-QPetSuiteNative $pythons.astrbot @('--version') | Out-String).Trim()
    $runtimeVersions.maibotPython = (Invoke-QPetSuiteNative $pythons.maibot @('--version') | Out-String).Trim()
    $runtimeVersions.git = (Invoke-QPetSuiteNative $git @('--version') | Out-String).Trim()
    foreach ($id in @('ffmpeg', 'ffprobe')) {
        $versionOutput = @(Invoke-QPetSuiteNative $paths[$id] @('-version'))
        if ($versionOutput.Count -eq 0) { throw ('The private ' + $id + ' executable did not report its version.') }
        $runtimeVersions[$id] = [string]$versionOutput[0]
    }
    $provenance = Get-QPetSuiteSourceProvenance $sourceRoot $git
    $installation = [ordered]@{ schemaVersion = 1; root = $Root; qpetHome = $qpetData; sourceMode = $SourceMode
        repository = $sourceRoot; installedAt = [DateTime]::UtcNow.ToString('o'); sourceBuild = $sourceBuild
        repositoryCommit = $provenance.commit; repositoryDirty = $provenance.dirty
        paths = $paths; versions = $versions; runtimeVersions = $runtimeVersions }
    $updateAnchor = Get-QPetSuiteProperty $previous 'localUpdateRoot'
    if ($updateAnchor) { $installation.localUpdateRoot = Get-QPetSuiteAnchorRoot $Root }
    # The generator uses the verified installed paths, including the persistent
    # LLBot working directory instead of guessing a release Desktop layout.
    Write-QPetSuiteJson (Join-Path $Root 'state/install.json') $installation
    Invoke-QPetSuiteNative $python @((Join-Path $Root 'control\tools\suite\configure.py'), '--root', $Root, 'init') | Out-Host
    Assert-QPetSuiteInitialized $Root
    if (!$NoBind) {
        $bindingRoot = Get-QPetSuiteAnchorRoot $Root
        [Environment]::SetEnvironmentVariable('Q_PET_SUITE_ROOT', $bindingRoot, 'User')
        $env:Q_PET_SUITE_ROOT = $bindingRoot
        Write-QPetSuiteJson (Join-Path $qpetData 'suite-location.json') @{ root = $bindingRoot }
    }
    if (!$SkipQPet) {
        $qpetInstaller = Join-Path $PSScriptRoot 'Install-Codex.ps1'
        if (!(Test-Path -LiteralPath $qpetInstaller -PathType Leaf)) { throw 'Q-PET source is missing. Run the installer from a complete Q-PET checkout, or use -SkipQPet for component-only repair.' }
        $programRoot = if ($StageQPet) { Join-Path $Root 'qpet-program' } else { $qpetData }
        & $qpetInstaller -Standalone -Desktop -Agent proxy -QPetHome $programRoot -NoStart:$NoStart -StageProgram:$StageQPet
    }
    Complete-QPetSuiteRelocation $Root $relocation
    Write-Host ''
    Write-Host 'The suite is installed. Open Q-PET > Integrated components to configure its QQ scopes and model.'
    Write-Host ('Runtime directory: ' + $Root)
    Write-Host 'LLBot Auth Token, QQ account login and upstream first-run terms still require your own input.'
    $operationLock.Dispose(); $operationLock = $null
    if (!$NoStart) { Open-QPetSuiteDesktop }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally { if ($operationLock) { $operationLock.Dispose() } }
