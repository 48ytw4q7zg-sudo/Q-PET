[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
Import-Module (Join-Path $repo 'tools/suite/QPetSuite.psm1') -Force -DisableNameChecking
$module = Import-Module (Join-Path $repo 'tools/suite/QPetSourceBuild.psm1') -Force -PassThru -DisableNameChecking
$native = (Get-Command Invoke-QPetSuiteNative).ScriptBlock
$python = (Get-Command python -ErrorAction Stop).Source
$validator = Join-Path $repo 'tools/suite/llbot_dependencies.py'
$sourceHelper = Join-Path $repo 'tools/suite/source_build.py'
$fixture = Join-Path ([IO.Path]::GetTempPath()) ('qpet-llbot-dependencies-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($fixture)
$checks = 0

function Assert-That([bool]$Condition, [string]$Message) {
    if (!$Condition) { throw ('FAIL: ' + $Message) }
    $script:checks++
}
function Assert-Throws([scriptblock]$Action, [string]$Pattern, [string]$Message) {
    try { & $Action | Out-Null } catch {
        if ($_.Exception.Message -notmatch $Pattern) { throw ('FAIL: ' + $Message + ': ' + $_.Exception.Message) }
        $script:checks++
        return
    }
    throw ('FAIL: ' + $Message)
}
function Copy-FixtureFile([string]$Source, [string]$Target) {
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $Target))
    Copy-Item -LiteralPath $Source -Destination $Target
}
function Reset-StagedSources {
    if (Test-Path -LiteralPath $script:staged) { Remove-Item -LiteralPath $script:staged -Recurse -Force }
    foreach ($entry in $script:receipt.inputs.PSObject.Properties) {
        Copy-FixtureFile (Join-Path $script:inputRepo $entry.Name) (Join-Path $script:staged $entry.Name.Substring(7))
    }
    Invoke-QPetSuiteNative $script:python @($script:validator, 'stage', $script:inputRepo, $script:staged) | Out-Null
    $script:state.Steps.Clear()
    $script:state.Failure = ''
    $script:state.Mutation = ''
    $script:state.VersionMismatch = ''
}
function Assert-ProcessEnvironment {
    foreach ($name in $script:environmentNames) {
        if (![object]::Equals([Environment]::GetEnvironmentVariable($name, 'Process'), $script:before[$name])) {
            throw ('FAIL: The process environment did not exactly restore ' + $name + ' (including absent versus empty).')
        }
    }
    $script:checks++
}
function Set-FixtureEnvironment([string]$Name, $Value) {
    if ($null -eq $Value) { [Environment]::SetEnvironmentVariable($Name, [NullString]::Value, 'Process') }
    else { [Environment]::SetEnvironmentVariable($Name, [string]$Value, 'Process') }
}
function Assert-FrozenCleanup {
    Assert-ProcessEnvironment
    Assert-That (@(Get-ChildItem -LiteralPath $script:staged -Force -Recurse |
        Where-Object { $_.Name -like '.qpet-llbot-npm-*' -or $_.Name -like '.qpet-frozen-yarn-*' }).Count -eq 0) 'Every failure must restore all process overrides and remove only the temporary build configuration.'
}

$environmentNames = @('PATH', 'NODE_OPTIONS', 'NODE_PATH', 'ESBUILD_BINARY_PATH', 'YARN_IGNORE_PATH',
    'YARN_ENABLE_IMMUTABLE_INSTALLS', 'YARN_CHECKSUM_BEHAVIOR', 'YARN_NPM_REGISTRY_SERVER', 'YARN_NODE_LINKER', 'YARN_RC_FILENAME', 'YARN_INJECT_ENVIRONMENT_FILES')
$originalEnvironment = @{}
foreach ($name in $environmentNames) { $originalEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
try {
    # Use the real reviewed manifests, receipts, lock bytes and Python verifier.
    # Only dependency-install/build subprocesses are replaced by failure probes.
    $inputRepo = Join-Path $fixture 'source inputs'
    $staged = Join-Path $fixture 'staged sources'
    # This is outside the staged inputs and belongs to the caller. The actual
    # production helper must isolate it, not edit or reject personal settings.
    $ancestorConfig = Join-Path $fixture '.yarnrc.yml'
    [IO.File]::WriteAllText($ancestorConfig, "enableNetwork: false`nyarnPath: ./unrelated-user-yarn.cjs`n")
    $ancestorHash = (Get-FileHash -LiteralPath $ancestorConfig -Algorithm SHA256).Hash
    $receipt = Get-Content -LiteralPath (Join-Path $repo 'patches/llbot/dependencies/lock-inputs.json') -Raw | ConvertFrom-Json
    foreach ($entry in $receipt.inputs.PSObject.Properties) {
        Copy-FixtureFile (Join-Path $repo $entry.Name) (Join-Path $inputRepo $entry.Name)
    }
    foreach ($name in @('lock-inputs.json', 'yarn.lock', 'webui.package-lock.json')) {
        $relative = 'patches/llbot/dependencies/' + $name
        Copy-FixtureFile (Join-Path $repo $relative) (Join-Path $inputRepo $relative)
    }
    $proof = Invoke-QPetSuiteNative $python @($validator, 'plan', $inputRepo) | Out-String | ConvertFrom-Json
    $node = Join-Path $fixture 'managed node/node.exe'
    $npm = Join-Path (Split-Path -Parent $node) 'node_modules/npm/bin/npm-cli.js'
    $yarn = Join-Path $fixture 'managed yarn/yarn.js'
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $npm))
    [IO.File]::WriteAllText($npm, 'fixture npm entry')
    $state = [pscustomobject]@{
        Node = $node; Npm = $npm; Yarn = $yarn; Proof = $proof; Staged = $staged
        Steps = [Collections.Generic.List[object]]::new(); Failure = ''; Mutation = ''; VersionMismatch = ''
        CachePlan = $null; SourceHelper = $sourceHelper
        # This suite isolates LLBot behavior; Python contracts have their own
        # real-file and production-function tests in python-*.tests.ps1.
        PythonProof = [pscustomobject]@{ fingerprint = ('b' * 64); inputs = @{ fixture = 'input' }; locks = @{ fixture = 'lock' } }
        PythonIdentity = [pscustomobject]@{ runtimes = @{ fixture = 'identity' } }
    }
    & $module {
        param($State, $RealNative)
        $script:DependencyProbe = $State
        $script:DependencyNative = $RealNative
        function script:Invoke-QPetSuiteNative {
            param([string]$Executable, [string[]]$Arguments)
            if ($Executable -ceq $script:DependencyProbe.Node) {
                foreach ($name in @('NODE_OPTIONS', 'NODE_PATH')) {
                    if ($null -ne [Environment]::GetEnvironmentVariable($name, 'Process')) { throw ('The manager probe did not remove ' + $name + '.') }
                }
                $name = if ($Arguments.Count -eq 1 -and $Arguments[0] -ceq '--version') { 'node' }
                    elseif ($Arguments.Count -eq 2 -and $Arguments[1] -ceq '--version' -and $Arguments[0] -ceq $script:DependencyProbe.Npm) { 'npm' }
                    elseif ($Arguments.Count -eq 2 -and $Arguments[1] -ceq '--version' -and $Arguments[0] -ceq $script:DependencyProbe.Yarn) { 'yarn' }
                    else { throw 'Unexpected fixture tool execution.' }
                if ($script:DependencyProbe.VersionMismatch -ceq $name) { return '0.0.0' }
                if ($env:YARN_RC_FILENAME -cnotmatch '^\.qpet-yarn-version-[a-f0-9]{32}\.yml$') { throw 'The version probe inherited unrelated Yarn configuration.' }
                if ($env:YARN_INJECT_ENVIRONMENT_FILES -cnotmatch '\.qpet-yarn-version-env-[a-f0-9]{32}\.env\?$' -or
                    ![IO.Path]::IsPathRooted($env:YARN_INJECT_ENVIRONMENT_FILES.TrimEnd('?')) -or
                    (Test-Path -LiteralPath $env:YARN_INJECT_ENVIRONMENT_FILES.TrimEnd('?'))) { throw 'The manager probe did not disable implicit environment-file injection.' }
                $value = Get-QPetSuiteProperty $script:DependencyProbe.Proof.managers $name
                if ($name -eq 'node') { return 'v' + $value }
                return $value
            }
            if ($script:DependencyProbe.CachePlan -and $Arguments.Count -ge 2 -and
                $Arguments[0] -ceq $script:DependencyProbe.SourceHelper -and $Arguments[1] -ceq 'plan') {
                return $script:DependencyProbe.CachePlan | ConvertTo-Json -Depth 30
            }
            & $script:DependencyNative $Executable $Arguments
        }
        function script:Invoke-QPetSuiteBuildStep {
            param([string]$Directory, [string]$Executable, [string[]]$Arguments)
            if ($Executable -cne $script:DependencyProbe.Node) { throw 'The frozen build selected an external executable.' }
            $phase = if ($Arguments[0] -ceq '-e') { 'native-probe' } else { $Arguments[1] }
            $script:DependencyProbe.Steps.Add([pscustomobject]@{ Directory = $Directory; Arguments = $Arguments; Phase = $phase })
            foreach ($name in @('ESBUILD_BINARY_PATH', 'NODE_OPTIONS', 'NODE_PATH')) {
                if ($null -ne [Environment]::GetEnvironmentVariable($name, 'Process')) { throw ('The build did not remove the external ' + $name + ' override.') }
            }
            $core = Join-Path $script:DependencyProbe.Staged 'llbot-core'
            if ($env:YARN_RC_FILENAME -cnotmatch '^\.qpet-frozen-yarn-[a-f0-9]{32}\.yml$' -or
                [IO.File]::ReadAllText((Join-Path $core $env:YARN_RC_FILENAME)) -cne [IO.File]::ReadAllText((Join-Path $core '.yarnrc.yml'))) {
                throw 'The build did not isolate the exact reviewed Yarn configuration.'
            }
            if ($env:YARN_INJECT_ENVIRONMENT_FILES -cnotmatch '\.qpet-frozen-env-[a-f0-9]{32}\.env\?$' -or
                ![IO.Path]::IsPathRooted($env:YARN_INJECT_ENVIRONMENT_FILES.TrimEnd('?')) -or
                (Test-Path -LiteralPath $env:YARN_INJECT_ENVIRONMENT_FILES.TrimEnd('?'))) { throw 'The build did not disable implicit environment-file injection.' }
            if ($phase -ceq $script:DependencyProbe.Failure) { throw ('Injected dependency process failure: ' + $phase) }
            if ($phase -ceq $script:DependencyProbe.Mutation) {
                $path = if ($phase -ceq 'ci') { 'llbot-core/yarn.lock' }
                    else { 'llbot-core/src/plugin/internal/service/webui/FE/package-lock.json' }
                [IO.File]::AppendAllText((Join-Path $script:DependencyProbe.Staged $path), "`nchanged-by-fixture")
            }
        }
        function script:Install-QPetSuiteBuildTool {
            param([string]$Root, [string]$Name, $Spec, [string]$Python)
            if ($Name -cne 'yarn') { throw 'A cache hit attempted to install unrelated build tools.' }
            return $script:DependencyProbe.Yarn
        }
        function script:Get-QPetSuitePythonDependencyProof {
            return $script:DependencyProbe.PythonProof
        }
        function script:Get-QPetSuitePythonIdentityProof {
            return $script:DependencyProbe.PythonIdentity
        }
    } $state $native

    Reset-StagedSources
    foreach ($name in $environmentNames | Where-Object { $_ -ne 'PATH' }) {
        [Environment]::SetEnvironmentVariable($name, 'qpet-fixture-override', 'Process')
    }
    $before = @{}
    foreach ($name in $environmentNames) { $before[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
    Invoke-QPetSuiteLlbotFrozenBuild $inputRepo $staged $node $npm $yarn $python $proof
    Assert-That (($state.Steps.Phase -join ',') -ceq 'install,ci,native-probe,build,build-webui') 'Install the frozen frontend before SDK/builtin compilation, with a native execution probe.'
    Assert-That (($state.Steps[0].Arguments -contains '--immutable') -and
        ($state.Steps[0].Arguments -contains '--mode=skip-build')) 'The original unlocked root postinstall must never run during dependency installation.'
    foreach ($flag in @('--ignore-scripts', '--include=dev', '--include=optional', '--include=peer')) {
        Assert-That ($state.Steps[1].Arguments -contains $flag) 'The frontend must include locked build/native dependencies without install hooks.'
    }
    Assert-That ($state.Steps[1].Directory -ceq (Join-Path $staged 'llbot-core/src/plugin/internal/service/webui/FE')) 'npm ci must operate on the frontend lock, not the Yarn workspace root.'
    Assert-That ($state.Steps[2].Arguments[1].Contains('transformSync')) 'The native probe must execute esbuild, not only read its package version.'
    foreach ($name in $environmentNames) {
        Assert-That ([object]::Equals([Environment]::GetEnvironmentVariable($name, 'Process'), $before[$name])) 'Frozen builds must exactly restore every process override.'
    }
    Assert-That (@(Get-ChildItem -LiteralPath $staged -Directory -Force | Where-Object Name -Like '.qpet-llbot-npm-*').Count -eq 0) 'Temporary npm configuration must be removed without changing user configuration.'
    Assert-That (@(Get-ChildItem -LiteralPath (Join-Path $staged 'llbot-core') -File -Force | Where-Object Name -Like '.qpet-frozen-yarn-*').Count -eq 0) 'The temporary Yarn configuration must be removed after restoring the caller environment.'
    Assert-That ((Get-FileHash -LiteralPath $ancestorConfig -Algorithm SHA256).Hash -ceq $ancestorHash) 'The ancestor configuration must remain byte-identical while the production build selects an isolated reviewed configuration.'

    foreach ($phase in @('install', 'ci', 'native-probe', 'build')) {
        Reset-StagedSources
        $state.Failure = $phase
        Assert-Throws { Invoke-QPetSuiteLlbotFrozenBuild $inputRepo $staged $node $npm $yarn $python $proof } 'Injected dependency process failure' 'A failed installer/native/compiler process must stop the build.'
        Assert-That ($state.Steps[$state.Steps.Count - 1].Phase -ceq $phase) 'Nothing may run after the failing dependency operation.'
        Assert-FrozenCleanup
    }
    foreach ($name in @('node', 'npm', 'yarn')) {
        Reset-StagedSources
        $state.VersionMismatch = $name
        Assert-Throws { Invoke-QPetSuiteLlbotFrozenBuild $inputRepo $staged $node $npm $yarn $python $proof } 'version does not match' 'Every managed package-manager version must match the proof before installation.'
        Assert-That ($state.Steps.Count -eq 0) 'A version mismatch must not begin an install.'
        Assert-FrozenCleanup
    }
    foreach ($configName in @('.yarnrc.yml', '.env.yarn')) {
        Reset-StagedSources
        [IO.File]::WriteAllText((Join-Path $staged $configName), "unreviewed-configuration`n")
        Assert-Throws { Invoke-QPetSuiteLlbotFrozenBuild $inputRepo $staged $node $npm $yarn $python $proof } 'Command failed' 'An unrecorded configuration or environment file inside staging must fail input validation before installation.'
        Assert-That ($state.Steps.Count -eq 0) 'An unrecorded staging configuration must not begin an install.'
        Assert-FrozenCleanup
    }
    foreach ($phase in @('ci', 'build-webui')) {
        Reset-StagedSources
        $state.Mutation = $phase
        Assert-Throws { Invoke-QPetSuiteLlbotFrozenBuild $inputRepo $staged $node $npm $yarn $python $proof } 'Command failed' 'Real verifier must reject a lock modified by dependency installation or compilation.'
        Assert-That ($state.Steps[$state.Steps.Count - 1].Phase -ceq $phase) 'Lock mutation must be detected at the next boundary before another phase.'
        Assert-FrozenCleanup
    }

    # .NET 9+ can preserve an empty process variable. Passing PowerShell $null
    # to the string overload can instead create that empty value, so nonempty
    # sentinels alone cannot verify restoration of an originally absent input.
    # Older runtimes normalize an explicitly empty value to absence; snapshot
    # the representation they actually support and require exact restoration.
    foreach ($initial in @(
        [pscustomobject]@{ name = 'absent'; value = $null },
        [pscustomobject]@{ name = 'empty'; value = '' },
        [pscustomobject]@{ name = 'nonempty'; value = 'qpet-fixture-original-value' }
    )) {
        foreach ($name in $environmentNames | Where-Object { $_ -ne 'PATH' }) { Set-FixtureEnvironment $name $initial.value }
        $before = @{}
        foreach ($name in $environmentNames) { $before[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
        Reset-StagedSources
        [void](Get-QPetSuiteLlbotManagerVersions $node $npm $yarn $proof)
        Assert-ProcessEnvironment
        $state.VersionMismatch = 'yarn'
        Assert-Throws { Get-QPetSuiteLlbotManagerVersions $node $npm $yarn $proof } 'version does not match' ('A failed manager probe must preserve the ' + $initial.name + ' environment state.')
        Assert-ProcessEnvironment
        Reset-StagedSources
        Invoke-QPetSuiteLlbotFrozenBuild $inputRepo $staged $node $npm $yarn $python $proof
        Assert-FrozenCleanup
        Reset-StagedSources
        $state.Failure = 'install'
        Assert-Throws { Invoke-QPetSuiteLlbotFrozenBuild $inputRepo $staged $node $npm $yarn $python $proof } 'Injected dependency process failure' ('A failed frozen install must preserve the ' + $initial.name + ' environment state.')
        Assert-FrozenCleanup
    }

    Reset-StagedSources
    $record = Join-Path $fixture 'build.json'
    $newBuild = [pscustomobject]@{ buildId = ('a' * 64); llbotDependencies = $proof; pythonDependencies = $state.PythonProof; pythonIdentity = $state.PythonIdentity }
    Write-QPetSuiteFrozenBuildRecord $inputRepo $staged $python $proof $record $newBuild (Join-Path $fixture 'suite') (Get-QPetSuiteManifest)
    $recordHash = (Get-FileHash -LiteralPath $record -Algorithm SHA256).Hash
    [IO.File]::AppendAllText((Join-Path $staged 'llbot-onebot11/package-lock.json'), "`nchanged-after-build")
    Assert-Throws { Write-QPetSuiteFrozenBuildRecord $inputRepo $staged $python $proof $record $newBuild (Join-Path $fixture 'suite') (Get-QPetSuiteManifest) } 'Command failed' 'A final plugin lock change must prevent a new successful build record.'
    Assert-That ((Get-FileHash -LiteralPath $record -Algorithm SHA256).Hash -ceq $recordHash) 'Rejected completion must leave the previous record unchanged.'
    $changedProof = $proof | ConvertTo-Json -Depth 30 | ConvertFrom-Json
    $changedProof.managers.npm = '11.19.2'
    Assert-Throws { Assert-QPetSuiteLlbotDependencyProof $proof $changedProof -Cached } 'cached LLBot dependency proof' 'The complete cached proof must match, even when its fingerprint was copied unchanged.'
    Assert-Throws { Assert-QPetSuiteLlbotDependencyProof $proof $changedProof -Bound } 'changed after the source plan' 'Staging must remain bound to the initial proof, not accept a newly recomputed one.'

    # Exercise the actual cached-build branch with real artifact hashing. The
    # strict file set is confined to artifacts; instance-owned files survive.
    Reset-StagedSources
    $manifest = Get-QPetSuiteManifest
    $state.CachePlan = [pscustomobject]@{ buildId = ('a' * 64); sources = [pscustomobject]@{}; llbotDependencies = $proof; pythonDependencies = $state.PythonProof }
    $buildRoot = Join-Path $inputRepo ('.runtime/build/vendor-' + ('a' * 20))
    $artifacts = Join-Path $buildRoot 'artifacts'
    $checksums = Join-Path $buildRoot 'artifacts.sha256.json'
    $cacheRecord = Join-Path $buildRoot 'build.json'
    $dashboard = Get-Content -LiteralPath (Join-Path $repo 'vendor/maibot/dashboard/package.json') -Raw | ConvertFrom-Json
    Copy-FixtureFile (Join-Path $repo 'vendor/maibot/dashboard/package.json') (Join-Path $inputRepo 'vendor/maibot/dashboard/package.json')
    foreach ($relative in @('llbot/llbot.js', 'maibot-onebot/_manifest.json',
        ('wheels/astrbot-' + $manifest.components.astrbot.version + '-py3-none-any.whl'),
        ('wheels/maibot-' + $manifest.components.maibot.version + '-py3-none-any.whl'),
        ('wheels/maibot_dashboard-' + $dashboard.version + '-py3-none-any.whl'))) {
        $file = Join-Path $artifacts $relative
        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $file))
        [IO.File]::WriteAllText($file, ('artifact fixture: ' + $relative))
    }
    Invoke-QPetSuiteNative $python @($sourceHelper, 'manifest', $artifacts, $checksums) | Out-Null
    $private = Join-Path $fixture 'suite/instances/llbot/personal-plugin.txt'
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $private))
    [IO.File]::WriteAllText($private, 'retain-private-data')
    $paths = [pscustomobject]@{ node = $node; python = $python; uv = 'fixture-unused-uv' }
    $cache = [pscustomobject]@{ buildId = $state.CachePlan.buildId; artifactDirectory = 'old-location'; llbotDependencies = $proof
        pythonDependencies = $state.PythonProof; pythonIdentity = $state.PythonIdentity }
    Write-QPetSuiteJson $cacheRecord $cache
    $reused = Build-QPetSuiteSources (Join-Path $fixture 'suite') $inputRepo $paths $manifest
    Assert-That ($reused.artifactDirectory -ceq $artifacts -and $state.Steps.Count -eq 0) 'An intact proved cache must be validated and rebound without dependency installation.'
    $cache.PSObject.Properties.Remove('llbotDependencies')
    Write-QPetSuiteJson $cacheRecord $cache
    Assert-Throws { Build-QPetSuiteSources (Join-Path $fixture 'suite') $inputRepo $paths $manifest } 'cached LLBot dependency proof' 'An older cache cannot be promoted to frozen provenance without rebuilding.'
    Assert-That ((Test-Path -LiteralPath $artifacts) -and [IO.File]::ReadAllText($private) -ceq 'retain-private-data') 'Refusing old cache provenance must retain cache and personal files.'
    $cache | Add-Member -NotePropertyName llbotDependencies -NotePropertyValue $proof
    Write-QPetSuiteJson $cacheRecord $cache
    $extra = Join-Path $artifacts 'llbot/unrecorded.js'
    [IO.File]::WriteAllText($extra, 'unrecorded-runtime-file')
    Assert-Throws { Build-QPetSuiteSources (Join-Path $fixture 'suite') $inputRepo $paths $manifest } 'Command failed' 'A pure source-build cache must reject an unrecorded runtime artifact.'
    Invoke-QPetSuiteNative $python @($sourceHelper, 'verify', $artifacts, $checksums) | Out-Null
    Assert-That ((Test-Path -LiteralPath $extra) -and [IO.File]::ReadAllText($private) -ceq 'retain-private-data') 'Non-strict installed-data verification and refusal must not delete extra or personal files.'
    Write-Output ('PASS LLBot frozen dependency boundaries: ' + $checks + ' assertions; real lock validation, process failures, proof binding and cache file sets.')
} finally {
    foreach ($name in $originalEnvironment.Keys) { Set-FixtureEnvironment $name $originalEnvironment[$name] }
    Remove-Module $module -Force -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $fixture) { Remove-Item -LiteralPath $fixture -Recurse -Force }
}
