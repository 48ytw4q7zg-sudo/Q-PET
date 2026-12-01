Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'QPetPythonBuild.ps1')

function Get-QPetSuiteNpmCli {
    param([string]$Node)
    $directory = Split-Path -Parent $Node
    foreach ($relative in @('node_modules/npm/bin/npm-cli.js', '../lib/node_modules/npm/bin/npm-cli.js')) {
        $candidate = [IO.Path]::GetFullPath((Join-Path $directory $relative))
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
    }
    throw 'The managed Node installation is missing npm.'
}

function Install-QPetSuiteBuildTool {
    param([string]$Root, [string]$Name, $Spec, [string]$Python)
    $target = Join-Path $Root ('runtime/build-tools/' + $Name + '/' + $Spec.version)
    $entry = Join-Path $target $Spec.entryPoint
    if (Test-Path -LiteralPath $entry -PathType Leaf) { return $entry }
    $artifact = $Spec.artifact
    $algorithm = Get-QPetSuiteProperty $artifact 'algorithm' 'SHA256'
    $digest = Get-QPetSuiteProperty $artifact 'sha256'
    if ($algorithm -eq 'SHA512') { $digest = $artifact.sha512 }
    $archive = Get-QPetSuiteDownload $Root $artifact.url $artifact.filename $digest $algorithm
    $stage = Join-Path $Root ('cache/tool-' + [guid]::NewGuid().ToString('N'))
    try {
        if ($artifact.kind -eq 'zip') { Expand-QPetSuiteZip $archive $stage }
        else { Invoke-QPetSuiteNative $Python @((Join-Path $PSScriptRoot 'extract_archive.py'), $archive, $stage) | Out-Host }
        $source = Join-Path $stage $Spec.archiveRoot
        if (!(Test-Path -LiteralPath (Join-Path $source $Spec.entryPoint) -PathType Leaf)) { throw "Missing $Name entry point in its pinned archive." }
        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $target))
        if (Test-Path -LiteralPath $target) { throw "Incomplete managed build tool: $target" }
        [IO.Directory]::Move($source, $target)
    } finally { if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force } }
    return $entry
}

function Invoke-QPetSuiteBuildStep {
    param([string]$Directory, [string]$Executable, [string[]]$Arguments)
    Push-Location -LiteralPath $Directory
    try { Invoke-QPetSuiteNative $Executable $Arguments | Out-Host }
    finally { Pop-Location }
}

function Assert-QPetSuiteLlbotDependencyProof {
    param($Expected, $Actual = $null, [switch]$Cached, [switch]$Bound)
    $fingerprint = Get-QPetSuiteProperty $Expected 'fingerprint'
    $managers = Get-QPetSuiteProperty $Expected 'managers'
    if ($fingerprint -isnot [string] -or $fingerprint -cnotmatch '^[a-f0-9]{64}$' -or
        !$managers -or !(Get-QPetSuiteProperty $Expected 'inputs') -or !(Get-QPetSuiteProperty $Expected 'overlays')) {
        throw 'The LLBot source plan lacks its frozen dependency proof.'
    }
    foreach ($name in @('node', 'npm', 'yarn')) {
        $version = Get-QPetSuiteProperty $managers $name
        if ($version -isnot [string] -or $version -cnotmatch '^[0-9]+\.[0-9]+\.[0-9]+$') {
            throw ('The LLBot dependency proof lacks an exact ' + $name + ' version.')
        }
    }
    if (($Cached -or $Bound) -and ($null -eq $Actual -or
        ($Actual | ConvertTo-Json -Depth 30 -Compress) -cne ($Expected | ConvertTo-Json -Depth 30 -Compress))) {
        if ($Cached) { throw 'The cached LLBot dependency proof is missing or changed. Preserve the cache and explicitly rebuild the source products.' }
        throw 'The LLBot dependency inputs changed after the source plan. No successful build can be recorded.'
    }
}

function Assert-QPetSuiteLlbotStagedDependencies {
    param([string]$Repository, [string]$Source, [string]$Python, $Dependencies)
    $validator = Join-Path $PSScriptRoot 'llbot_dependencies.py'
    $observed = Invoke-QPetSuiteNative $Python @($validator, 'verify', $Repository, $Source) | Out-String | ConvertFrom-Json
    Assert-QPetSuiteLlbotDependencyProof $Dependencies $observed -Bound
}

function Write-QPetSuiteFrozenBuildRecord {
    param([string]$Repository, [string]$Source, [string]$Python, $Dependencies, [string]$Path, $Build, [string]$Root, $Manifest)
    Assert-QPetSuiteLlbotDependencyProof $Dependencies (Get-QPetSuiteProperty $Build 'llbotDependencies') -Bound
    Assert-QPetSuiteLlbotStagedDependencies $Repository $Source $Python $Dependencies
    Assert-QPetSuitePythonDependencyProof $Build.pythonDependencies (Get-QPetSuitePythonDependencyProof $Repository $Python $Source) -Compare
    # This is deliberately after the final external validator invocation.
    $identity = Get-QPetSuitePythonIdentityProof $Root $Manifest
    if (($identity | ConvertTo-Json -Depth 30 -Compress) -cne ($Build.pythonIdentity | ConvertTo-Json -Depth 30 -Compress)) {
        throw 'The Python interpreter identity changed before the final success record.'
    }
    Write-QPetSuiteJson $Path $Build
}

function Set-QPetSuiteBuildProcessVariable {
    param([string]$Name, $Value)
    # On newer .NET runtimes PowerShell's untyped $null can bind to an empty
    # string. Explicit NullString deletes the variable, while '' remains ''.
    if ($null -eq $Value) { [Environment]::SetEnvironmentVariable($Name, [NullString]::Value, 'Process') }
    else { [Environment]::SetEnvironmentVariable($Name, [string]$Value, 'Process') }
}

function Get-QPetSuiteLlbotManagerVersions {
    param([string]$Node, [string]$Npm, [string]$Yarn, $Dependencies)
    Assert-QPetSuiteLlbotDependencyProof $Dependencies
    # A managed executable must not inherit a global Node loader or be replaced
    # by Yarn's yarnPath setting. Restore process-only overrides on every exit.
    $saved = @{}
    foreach ($name in @('NODE_OPTIONS', 'NODE_PATH', 'YARN_IGNORE_PATH', 'YARN_RC_FILENAME', 'YARN_INJECT_ENVIRONMENT_FILES')) {
        $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
    }
    try {
        Set-QPetSuiteBuildProcessVariable 'NODE_OPTIONS' $null
        Set-QPetSuiteBuildProcessVariable 'NODE_PATH' $null
        Set-QPetSuiteBuildProcessVariable 'YARN_IGNORE_PATH' '1'
        # Even --version can load ancestor/home configuration. A unique name
        # makes this identity probe independent of unrelated Yarn rc files.
        Set-QPetSuiteBuildProcessVariable 'YARN_RC_FILENAME' ('.qpet-yarn-version-' + [guid]::NewGuid().ToString('N') + '.yml')
        $environmentFile = Join-Path ([IO.Path]::GetTempPath()) ('.qpet-yarn-version-env-' + [guid]::NewGuid().ToString('N') + '.env')
        Set-QPetSuiteBuildProcessVariable 'YARN_INJECT_ENVIRONMENT_FILES' ($environmentFile + '?')
        $actual = [ordered]@{
            node = (Invoke-QPetSuiteNative $Node @('--version') | Out-String).Trim()
            npm = (Invoke-QPetSuiteNative $Node @($Npm, '--version') | Out-String).Trim()
            yarn = (Invoke-QPetSuiteNative $Node @($Yarn, '--version') | Out-String).Trim()
        }
        foreach ($name in @('node', 'npm', 'yarn')) {
            $expected = Get-QPetSuiteProperty $Dependencies.managers $name
            if ($name -eq 'node') { $expected = 'v' + $expected }
            if ($actual[$name] -cne $expected) {
                throw ('The managed ' + $name + ' version does not match the frozen LLBot dependency inputs.')
            }
        }
        return [pscustomobject]$actual
    } finally {
        foreach ($name in $saved.Keys) { Set-QPetSuiteBuildProcessVariable $name $saved[$name] }
    }
}

function Invoke-QPetSuiteLlbotFrozenBuild {
    param([string]$Repository, [string]$Source, [string]$Node, [string]$Npm, [string]$Yarn, [string]$Python, $Dependencies)
    Assert-QPetSuiteLlbotDependencyProof $Dependencies
    $core = Join-Path $Source 'llbot-core'
    $webui = Join-Path $core 'src/plugin/internal/service/webui/FE'
    $settings = Join-Path $Source ('.qpet-llbot-npm-' + [guid]::NewGuid().ToString('N'))
    $yarnConfigName = '.qpet-frozen-yarn-' + [guid]::NewGuid().ToString('N') + '.yml'
    $yarnConfig = Join-Path $core $yarnConfigName
    $createdYarnConfig = $false
    $overrides = @{
        PATH = (Split-Path -Parent $Node) + [IO.Path]::PathSeparator + $env:PATH
        NODE_OPTIONS = $null; NODE_PATH = $null; ESBUILD_BINARY_PATH = $null
        YARN_IGNORE_PATH = '1'; YARN_ENABLE_IMMUTABLE_INSTALLS = 'true'; YARN_CHECKSUM_BEHAVIOR = 'throw'
        YARN_NPM_REGISTRY_SERVER = 'https://registry.npmjs.org'; YARN_NODE_LINKER = 'node-modules'
        YARN_RC_FILENAME = $yarnConfigName
        # A unique absent optional file disables Yarn's implicit .env.yarn
        # loading, which could otherwise restore external Node/native options.
        YARN_INJECT_ENVIRONMENT_FILES = (Join-Path $core ('.qpet-frozen-env-' + [guid]::NewGuid().ToString('N') + '.env')) + '?'
    }
    $saved = @{}
    foreach ($name in $overrides.Keys) { $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
    try {
        foreach ($name in $overrides.Keys) { Set-QPetSuiteBuildProcessVariable $name $overrides[$name] }
        [void](Get-QPetSuiteLlbotManagerVersions $Node $Npm $Yarn $Dependencies)
        Assert-QPetSuiteLlbotStagedDependencies $Repository $Source $Python $Dependencies
        # Yarn otherwise merges ancestor/home rc files even with IGNORE_PATH.
        # Use only a byte copy of the already verified component configuration;
        # the unique basename cannot select an unrelated ordinary .yarnrc.yml.
        [IO.File]::Copy((Join-Path $core '.yarnrc.yml'), $yarnConfig, $false)
        $createdYarnConfig = $true
        [void][IO.Directory]::CreateDirectory($settings)
        $userConfig = Join-Path $settings 'user.npmrc'
        $globalConfig = Join-Path $settings 'global.npmrc'
        [IO.File]::WriteAllText($userConfig, '', [Text.UTF8Encoding]::new($false))
        [IO.File]::WriteAllText($globalConfig, '', [Text.UTF8Encoding]::new($false))
        # The upstream root postinstall performs an unlocked WebUI npm install.
        # Skip only installation hooks, then run the unchanged SDK/core scripts
        # after explicitly installing the separate frontend from its real lock.
        # Do not use yarn rebuild: it can also run the unbuilt root postinstall.
        Invoke-QPetSuiteBuildStep $core $Node @($Yarn, 'install', '--immutable', '--mode=skip-build')
        Invoke-QPetSuiteBuildStep $webui $Node @($Npm, 'ci', '--ignore-scripts', '--no-audit', '--no-fund',
            '--include=dev', '--include=optional', '--include=peer', ('--userconfig=' + $userConfig),
            ('--globalconfig=' + $globalConfig), '--registry=https://registry.npmjs.org')
        Assert-QPetSuiteLlbotStagedDependencies $Repository $Source $Python $Dependencies
        # esbuild's API resolves the locked platform optional package directly.
        # A real transform validates that binary; no install-script download or
        # general native rebuild is used to hide missing platform dependencies.
        $probe = "const esbuild = require('esbuild'); const result = esbuild.transformSync('const answer: number = 42', {loader: 'ts'}); if (!result.code.includes('42')) throw new Error('esbuild transform failed'); console.log('Verified esbuild ' + esbuild.version + ' native transform');"
        Invoke-QPetSuiteBuildStep $core $Node @('-e', $probe)
        Invoke-QPetSuiteBuildStep $core $Node @($Yarn, 'build')
        Invoke-QPetSuiteBuildStep $core $Node @($Yarn, 'build-webui')
        Assert-QPetSuiteLlbotStagedDependencies $Repository $Source $Python $Dependencies
    } finally {
        foreach ($name in $saved.Keys) { Set-QPetSuiteBuildProcessVariable $name $saved[$name] }
        if ($createdYarnConfig -and (Test-Path -LiteralPath $yarnConfig)) { Remove-Item -LiteralPath $yarnConfig -Force }
        if (Test-Path -LiteralPath $settings) { Remove-Item -LiteralPath $settings -Recurse -Force }
    }
}

function Copy-QPetSuiteBuildTree {
    param([string]$Source, [string]$Destination)
    if (!(Test-Path -LiteralPath $Source -PathType Container)) { throw "Missing build output: $Source" }
    [void][IO.Directory]::CreateDirectory($Destination)
    Get-ChildItem -LiteralPath $Source -Force | Copy-Item -Destination $Destination -Recurse -Force
}

function Install-QPetSuitePluginDependencies {
    param([string]$PackageRoot, [string]$SourceRoot, [string]$Node, [string]$Npm)
    # These must resolve to the host's actual singleton objects. A second Cordis
    # or SDK copy breaks service injection even when the versions are equal.
    $shared = @('@luckylillia-dev/plugin-sdk', '@luckylillia/plugin-sdk', 'cordis', 'cosmokit', 'schemastery',
        '@standard-schema/spec', '@satorijs/element', '@satorijs/protocol')
    $stage = Join-Path (Split-Path -Parent $PackageRoot) ('dependencies-' + [guid]::NewGuid().ToString('N'))
    try {
        [void][IO.Directory]::CreateDirectory($stage)
        foreach ($name in @('package.json', 'package-lock.json')) {
            $inputFile = Join-Path $SourceRoot $name
            if (!(Test-Path -LiteralPath $inputFile -PathType Leaf)) { throw "Missing pinned plugin dependency input: $inputFile" }
            Copy-Item -LiteralPath $inputFile -Destination (Join-Path $stage $name)
        }
        # Use the same dependency versions/integrities as the source build. A
        # second loose npm install can select incompatible transitive releases
        # even when the plugin itself remains pinned. Host/other-plugin peers
        # are already built locally and must not be fetched as replacements.
        Invoke-QPetSuiteBuildStep $stage $Node @($Npm, 'ci', '--omit=dev', '--omit=peer', '--ignore-scripts', '--no-audit', '--no-fund')
        $modules = Join-Path $stage 'node_modules'
        if (Test-Path -LiteralPath $modules) {
            foreach ($name in $shared) {
                $duplicate = Join-Path $modules $name
                if (Test-Path -LiteralPath $duplicate) { Remove-Item -LiteralPath $duplicate -Recurse -Force }
            }
            # Package executables are not used by the plugin loader. Removing
            # .bin also keeps these portable runtime artifacts free of links.
            $bins = Join-Path $modules '.bin'
            if (Test-Path -LiteralPath $bins) { Remove-Item -LiteralPath $bins -Recurse -Force }
            [IO.Directory]::Move($modules, (Join-Path $PackageRoot 'node_modules'))
        }
    } finally { if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force } }
}

function Resolve-QPetSuiteCachedBuild {
    param([string]$BuildRoot, $Build, $Manifest, [string]$DashboardVersion)
    # A copied build record contains absolute paths from its former directory.
    # Its files were verified at the CURRENT location; reconstruct every path
    # from the pinned layout instead of ever following those cached strings.
    foreach ($version in @($Manifest.components.astrbot.version, $Manifest.components.maibot.version, $DashboardVersion)) {
        if ($version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+(?:[A-Za-z0-9.+-]*)$') { throw 'Invalid local wheel version.' }
    }
    $artifacts = Join-Path $BuildRoot 'artifacts'
    $wheels = Join-Path $artifacts 'wheels'
    $paths = [ordered]@{
        llbot = Join-Path $artifacts 'llbot'
        astrbotWheel = Join-Path $wheels ('astrbot-' + $Manifest.components.astrbot.version + '-py3-none-any.whl')
        maibotWheel = Join-Path $wheels ('maibot-' + $Manifest.components.maibot.version + '-py3-none-any.whl')
        maibotDashboardWheel = Join-Path $wheels ('maibot_dashboard-' + $DashboardVersion + '-py3-none-any.whl')
        maiOneBot = Join-Path $artifacts 'maibot-onebot'
    }
    foreach ($file in @((Join-Path $paths.llbot 'llbot.js'), $paths.astrbotWheel, $paths.maibotWheel,
        $paths.maibotDashboardWheel, (Join-Path $paths.maiOneBot '_manifest.json'))) {
        if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw 'A verified source build is missing a required local product.' }
    }
    $Build | Add-Member -NotePropertyName artifactDirectory -NotePropertyValue $artifacts -Force
    $Build | Add-Member -NotePropertyName checksums -NotePropertyValue (Join-Path $BuildRoot 'artifacts.sha256.json') -Force
    $Build | Add-Member -NotePropertyName artifacts -NotePropertyValue ([pscustomobject]$paths) -Force
    return $Build
}

function Build-QPetSuiteSources {
    param([string]$Root, [string]$Repository, $Paths, $Manifest, [switch]$Force)
    $helper = Join-Path $PSScriptRoot 'source_build.py'
    $python = $Paths.python; $node = $Paths.node; $uv = $Paths.uv
    $npm = Get-QPetSuiteNpmCli $node
    $description = Invoke-QPetSuiteNative $python @($helper, 'plan', $Repository) | Out-String | ConvertFrom-Json
    $dependencies = Get-QPetSuiteProperty $description 'llbotDependencies'
    Assert-QPetSuiteLlbotDependencyProof $dependencies
    $pythonDependencies = Get-QPetSuiteProperty $description 'pythonDependencies'
    Assert-QPetSuitePythonDependencyProof $pythonDependencies
    $pythonIdentity = Get-QPetSuitePythonIdentityProof $Root $Manifest
    $buildRoot = Join-Path $Repository ('.runtime/build/vendor-' + $description.buildId.Substring(0, 20))
    $resultFile = Join-Path $buildRoot 'build.json'
    $artifacts = Join-Path $buildRoot 'artifacts'
    $checksums = Join-Path $buildRoot 'artifacts.sha256.json'
    $previous = Read-QPetSuiteJson $resultFile
    if (!$Force -and $previous -and $previous.buildId -ceq $description.buildId) {
        Assert-QPetSuiteLlbotDependencyProof $dependencies (Get-QPetSuiteProperty $previous 'llbotDependencies') -Cached
        Assert-QPetSuitePythonDependencyProof $pythonDependencies (Get-QPetSuiteProperty $previous 'pythonDependencies') -Compare
        if (($pythonIdentity | ConvertTo-Json -Depth 30 -Compress) -cne
            ((Get-QPetSuiteProperty $previous 'pythonIdentity') | ConvertTo-Json -Depth 30 -Compress)) {
            throw 'The cached Python interpreter identity changed. Explicitly rebuild the source products.'
        }
    }
    $yarn = Install-QPetSuiteBuildTool $Root 'yarn' $Manifest.bootstrap.yarn $python
    $managerVersions = Get-QPetSuiteLlbotManagerVersions $node $npm $yarn $dependencies
    if (!$Force -and $previous -and $previous.buildId -ceq $description.buildId) {
        # Only a pure build cache has an exact file set. Installed instances may
        # contain personal/plugin data and retain the non-strict verifier.
        Invoke-QPetSuiteNative $python @($helper, 'verify', $artifacts, $checksums, '--strict') | Out-Host
        $dashboardVersion = (Read-QPetSuiteJson (Join-Path $Repository 'vendor/maibot/dashboard/package.json')).version
        $previous = Resolve-QPetSuiteCachedBuild $buildRoot $previous $Manifest $dashboardVersion
        Write-QPetSuiteJson $resultFile $previous
        Write-Host ('Using verified source build ' + $description.buildId.Substring(0, 20))
        return $previous
    }
    if (Test-Path -LiteralPath $buildRoot) {
        # This location is derived from a SHA-256 below the ignored build tree;
        # instances, user settings and vendor sources are never removed here.
        Remove-Item -LiteralPath $buildRoot -Recurse -Force
    }
    [void][IO.Directory]::CreateDirectory($buildRoot)
    $source = Join-Path $buildRoot 'src'
    Invoke-QPetSuiteNative $python @($helper, 'stage', $Repository, $source) | Out-Host
    Write-QPetSuiteJson (Join-Path $buildRoot 'sources.json') $description
    $pnpm = Install-QPetSuiteBuildTool $Root 'pnpm' $Manifest.bootstrap.pnpm $python
    $bun = Get-QPetSuiteProperty $Paths 'bun'
    if (!$bun) { $bun = Install-QPetSuiteBuildTool $Root 'bun' $Manifest.bootstrap.bun $python }
    $savedPath = $env:PATH
    $env:PATH = (Split-Path -Parent $bun) + [IO.Path]::PathSeparator + $env:PATH
    $savedElectronSkip = $env:ELECTRON_SKIP_BINARY_DOWNLOAD
    $savedDashboardBuild = $env:ASTRBOT_BUILD_DASHBOARD
    $env:ELECTRON_SKIP_BINARY_DOWNLOAD = '1'
    $env:ASTRBOT_BUILD_DASHBOARD = '0'
    try {
        $coreSource = Join-Path $source 'llbot-core'
        Write-Host 'Building vendored LLBot core and WebUI...'
        Invoke-QPetSuiteLlbotFrozenBuild $Repository $source $node $npm $yarn $python $dependencies
        $core = Join-Path $artifacts 'llbot'
        Copy-QPetSuiteBuildTree (Join-Path $coreSource 'dist') $core
        foreach ($required in @('llbot.js', 'llbot-manager.js', 'llbot-core.js', 'webui/index.html', 'node_modules/@luckylillia-dev/plugin-sdk/package.json')) {
            if (!(Test-Path -LiteralPath (Join-Path $core $required) -PathType Leaf)) { throw "LLBot source build lacks $required" }
        }
        Copy-Item -LiteralPath (Join-Path $coreSource 'LICENSE') -Destination (Join-Path $core 'LICENSE')

        Write-Host 'Restoring the verified NTQQ native bundle and building both local plugins...'
        $ntqqSource = Join-Path $source 'llbot-ntqq'
        $ntqqSpec = $Manifest.components.ntqq
        $nativeArchive = Get-QPetSuiteDownload $Root $ntqqSpec.artifact.url $ntqqSpec.artifact.filename $ntqqSpec.artifact.sha256
        $nativeStage = Join-Path $buildRoot 'native-release'
        Invoke-QPetSuiteNative $python @((Join-Path $PSScriptRoot 'extract_archive.py'), $nativeArchive, $nativeStage) | Out-Host
        Copy-QPetSuiteBuildTree (Join-Path $nativeStage 'package/native/production') (Join-Path $ntqqSource 'native/production')
        Invoke-QPetSuiteBuildStep $ntqqSource $node @($npm, 'ci', '--ignore-scripts', '--no-audit', '--no-fund')
        Invoke-QPetSuiteBuildStep $ntqqSource $node @($npm, 'run', 'check')
        Invoke-QPetSuiteBuildStep $ntqqSource $node @($npm, 'run', 'build')
        $onebotSource = Join-Path $source 'llbot-onebot11'
        Invoke-QPetSuiteBuildStep $onebotSource $node @($npm, 'ci', '--ignore-scripts', '--no-audit', '--no-fund')
        $registryNtqq = Join-Path $onebotSource 'node_modules/@luckylillia-dev/plugin-nt-protocol'
        if (Test-Path -LiteralPath $registryNtqq) { Remove-Item -LiteralPath $registryNtqq -Recurse -Force }
        Invoke-QPetSuiteBuildStep $onebotSource $node @('scripts/use-ntqq.mjs', $ntqqSource)
        Invoke-QPetSuiteBuildStep $onebotSource $node @($npm, 'run', 'check')
        Invoke-QPetSuiteBuildStep $onebotSource $node @($npm, 'run', 'build')
        $plugins = Join-Path $core 'data/plugins'
        foreach ($pair in @(@('ntqq', $ntqqSource), @('onebot11', $onebotSource))) {
            $spec = Get-QPetSuiteProperty $Manifest.components $pair[0]
            $plugin = Join-Path $plugins $spec.pluginDirectory
            [void][IO.Directory]::CreateDirectory($plugin)
            foreach ($name in @('package.json', 'README.md', 'LICENSE')) {
                Copy-Item -LiteralPath (Join-Path $pair[1] $name) -Destination (Join-Path $plugin $name)
            }
            Copy-QPetSuiteBuildTree (Join-Path $pair[1] 'lib') (Join-Path $plugin 'lib')
            if ($pair[0] -eq 'ntqq') {
                Copy-QPetSuiteBuildTree (Join-Path $pair[1] 'assets') (Join-Path $plugin 'assets')
                Copy-QPetSuiteBuildTree (Join-Path $pair[1] 'native/production') (Join-Path $plugin 'native/production')
            }
            Install-QPetSuitePluginDependencies $plugin $pair[1] $node $npm
        }
        # Import the real deployed server modules now, without binding ports or
        # configuring an account. Do not defer dependency errors until first QQ
        # login, after the entire source installation has already been reported.
        Invoke-QPetSuiteNative $node @((Join-Path $PSScriptRoot 'check_llbot_modules.mjs'), $core) | Out-Host

        Write-Host 'Building vendored AstrBot dashboard and local wheel...'
        $astrSource = Join-Path $source 'astrbot'
        $astrDashboard = Join-Path $astrSource 'dashboard'
        Invoke-QPetSuiteBuildStep $astrDashboard $node @($pnpm, 'install', '--frozen-lockfile', '--store-dir', (Join-Path $Root 'cache/pnpm-store'))
        Invoke-QPetSuiteBuildStep $astrDashboard $node @($pnpm, 'run', 'build')
        $versionFile = Join-Path $astrDashboard 'dist/assets/version'
        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $versionFile))
        [IO.File]::WriteAllText($versionFile, ('v' + $Manifest.components.astrbot.version + "`n"), [Text.UTF8Encoding]::new($false))
        Copy-QPetSuiteBuildTree (Join-Path $astrDashboard 'dist') (Join-Path $astrSource 'astrbot/dashboard/dist')
        $wheels = Join-Path $artifacts 'wheels'
        Invoke-QPetSuiteFrozenWheelBuild $Root $Repository $source $astrSource $python $Manifest.components.astrbot.python $uv $Manifest.bootstrap.uv.version $wheels $pythonDependencies
        $astrWheel = Join-Path $wheels ('astrbot-' + $Manifest.components.astrbot.version + '-py3-none-any.whl')
        Invoke-QPetSuiteNative $python @($helper, 'wheel', $astrWheel, '--package', 'astrbot') | Out-Host

        Write-Host 'Building vendored MaiBot dashboard and local wheels...'
        $maiSource = Join-Path $source 'maibot'
        $maiDashboard = Join-Path $maiSource 'dashboard'
        if ($env:GITHUB_ACTIONS -eq 'true') {
            # Match the pinned upstream CI transport policy. Package versions
            # and integrity hashes stay unchanged; only mirror URLs change.
            $bunLock = Join-Path $maiDashboard 'bun.lock'
            $lockText = [IO.File]::ReadAllText($bunLock).Replace('https://mirrors.cloud.tencent.com/npm/', 'https://registry.npmjs.org/').Replace('https://registry.npmmirror.com/', 'https://registry.npmjs.org/')
            [IO.File]::WriteAllText($bunLock, $lockText, [Text.UTF8Encoding]::new($false))
        }
        Invoke-QPetSuiteBuildStep $maiDashboard $bun @('install', '--frozen-lockfile')
        Invoke-QPetSuiteBuildStep $maiDashboard $bun @('run', 'build')
        $dashboardPackage = Join-Path $buildRoot 'maibot-dashboard-package'
        Invoke-QPetSuiteNative $python @($helper, 'dashboard', $maiSource, $dashboardPackage) | Out-Host
        Invoke-QPetSuiteFrozenWheelBuild $Root $Repository $source $dashboardPackage $python $Manifest.components.maibot.python $uv $Manifest.bootstrap.uv.version $wheels $pythonDependencies
        Invoke-QPetSuiteFrozenWheelBuild $Root $Repository $source $maiSource $python $Manifest.components.maibot.python $uv $Manifest.bootstrap.uv.version $wheels $pythonDependencies
        $maiWheel = Join-Path $wheels ('maibot-' + $Manifest.components.maibot.version + '-py3-none-any.whl')
        $dashboardVersion = (Read-QPetSuiteJson (Join-Path $maiDashboard 'package.json')).version
        $dashboardWheel = Join-Path $wheels ('maibot_dashboard-' + $dashboardVersion + '-py3-none-any.whl')
        Invoke-QPetSuiteNative $python @($helper, 'wheel', $maiWheel, '--package', 'src') | Out-Host
        Invoke-QPetSuiteNative $python @($helper, 'wheel', $dashboardWheel, '--package', 'maibot_dashboard', '--dashboard') | Out-Host
        Copy-QPetSuiteBuildTree (Join-Path $source 'maibot-onebot') (Join-Path $artifacts 'maibot-onebot')
        # Plugin preparation and subsequent builds must not silently change any
        # of the frozen dependency inputs before a successful build is recorded.
        $managerVersions = Get-QPetSuiteLlbotManagerVersions $node $npm $yarn $dependencies
        Assert-QPetSuiteLlbotStagedDependencies $Repository $source $python $dependencies
        Assert-QPetSuitePythonDependencyProof $pythonDependencies (Get-QPetSuitePythonDependencyProof $Repository $python $source) -Compare
        $finalIdentity = Get-QPetSuitePythonIdentityProof $Root $Manifest
        if (($pythonIdentity | ConvertTo-Json -Depth 30 -Compress) -cne ($finalIdentity | ConvertTo-Json -Depth 30 -Compress)) {
            throw 'The Python interpreter files changed during the source build. No success record was written.'
        }
        Invoke-QPetSuiteNative $python @($helper, 'manifest', $artifacts, $checksums) | Out-Host
        $build = [ordered]@{
            schemaVersion = 1; sourceMode = 'Vendor'; buildId = $description.buildId; sources = $description.sources
            llbotDependencies = $dependencies
            pythonDependencies = $pythonDependencies; pythonIdentity = $pythonIdentity
            createdAt = [DateTime]::UtcNow.ToString('o'); artifactDirectory = $artifacts; checksums = $checksums
            artifacts = @{ llbot = $core; astrbotWheel = $astrWheel; maibotWheel = $maiWheel; maibotDashboardWheel = $dashboardWheel
                maiOneBot = (Join-Path $artifacts 'maibot-onebot') }
            toolVersions = @{ node = $managerVersions.node; npm = $managerVersions.npm; uv = (& $uv --version | Out-String).Trim()
                astrbotPython = $Manifest.components.astrbot.python; maibotPython = $Manifest.components.maibot.python
                yarn = $managerVersions.yarn; pnpm = $Manifest.bootstrap.pnpm.version; bun = (& $bun --version | Out-String).Trim() }
        }
        Write-QPetSuiteFrozenBuildRecord $Repository $source $python $dependencies $resultFile ([pscustomobject]$build) $Root $Manifest
        return [pscustomobject]$build
    } finally {
        $env:PATH = $savedPath
        $env:ELECTRON_SKIP_BINARY_DOWNLOAD = $savedElectronSkip
        $env:ASTRBOT_BUILD_DASHBOARD = $savedDashboardBuild
    }
}

Export-ModuleMember -Function '*-QPetSuite*'
