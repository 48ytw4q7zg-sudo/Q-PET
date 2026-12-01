[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$suiteModule = Import-Module (Join-Path $repo 'tools/suite/QPetSuite.psm1') -Force -PassThru -DisableNameChecking
$module = Import-Module (Join-Path $repo 'tools/suite/QPetSourceBuild.psm1') -Force -PassThru -DisableNameChecking
$fixture = Join-Path ([IO.Path]::GetTempPath()) ('qpet-python-build-' + [guid]::NewGuid().ToString('N'))
$root = Join-Path $fixture 'suite with spaces'
[void][IO.Directory]::CreateDirectory((Join-Path $root 'cache'))
$script:checks = 0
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
function Set-FixtureVariable([string]$Name, $Value) {
    if ($null -eq $Value) { [Environment]::SetEnvironmentVariable($Name, [NullString]::Value, 'Process') }
    else { [Environment]::SetEnvironmentVariable($Name, [string]$Value, 'Process') }
}
$environmentNames = @('UV_INDEX_URL', 'UV_NO_VERIFY_HASHES', 'UV_NO_BUILD', 'UV_PYTHON_INSTALL_DIR',
    'UV_PYTHON_PREFERENCE', 'UV_PYTHON_DOWNLOADS', 'PIP_INDEX_URL', 'PIP_CONFIG_FILE',
    'PYTHONPATH', 'PYTHONHOME', 'PYTHONSTARTUP', 'PYTHONPYCACHEPREFIX', 'PYTHONDONTWRITEBYTECODE',
    'PYTHONUTF8', 'PYTHONIOENCODING', 'SOURCE_DATE_EPOCH', 'ASTRBOT_BUILD_DASHBOARD')
$original = @{}
foreach ($name in $environmentNames) { $original[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
function Assert-EnvironmentRestored {
    foreach ($name in $script:environmentNames) {
        if (![object]::Equals([Environment]::GetEnvironmentVariable($name, 'Process'), $script:before[$name])) {
            throw ('FAIL: Did not restore the exact environment value for ' + $name)
        }
    }
    $script:checks++
}
function Reset-FixtureState {
    $script:state.Calls.Clear()
    $script:state.Failure = ''; $script:state.WrongUv = $false
    $script:state.DriftAt = ''; $script:state.Drifted = $false
    $script:state.ProofChecks = 0; $script:state.BaseMatches = $true; $script:state.WheelMutation = ''
}
try {
    $proof = [pscustomobject]@{ fingerprint = ('a' * 64); inputs = [pscustomobject]@{ manifest = 'exact' }; locks = [pscustomobject]@{ build = 'frozen' } }
    $state = [pscustomobject]@{ Root = $root; Proof = $proof; Calls = [Collections.Generic.List[object]]::new()
        Failure = ''; WrongUv = $false; DriftAt = ''; Drifted = $false; ProofChecks = 0; BaseMatches = $true; WheelMutation = ''; Wheel = ''; Dashboard = '' }
    & $module {
        param($State)
        $script:PythonBuildFixture = $State
        function script:Get-QPetSuitePythonDependencyProof {
            param([string]$Repository, [string]$Python, [string]$Source)
            $script:PythonBuildFixture.ProofChecks++
            $copy = $script:PythonBuildFixture.Proof | ConvertTo-Json -Depth 20 | ConvertFrom-Json
            if ($script:PythonBuildFixture.Drifted) { $copy.fingerprint = 'b' * 64 }
            return $copy
        }
        function script:Test-QPetSuitePythonComponentRuntime {
            param([string]$Root, [string]$Id, [string]$Version)
            return $script:PythonBuildFixture.BaseMatches
        }
        function script:Invoke-QPetSuiteNative {
            param([string]$Executable, [string[]]$Arguments)
            $state = $script:PythonBuildFixture
            if ($Executable -ceq 'fixture-uv') {
                foreach ($name in @('UV_INDEX_URL', 'UV_NO_VERIFY_HASHES', 'UV_NO_BUILD', 'PIP_INDEX_URL', 'PIP_CONFIG_FILE', 'PYTHONPATH', 'PYTHONHOME', 'PYTHONSTARTUP', 'PYTHONPYCACHEPREFIX')) {
                    if ($null -ne [Environment]::GetEnvironmentVariable($name, 'Process')) { throw ('Inherited unsafe override ' + $name) }
                }
                if ($env:UV_PYTHON_INSTALL_DIR -cne (Join-Path $state.Root 'runtime/python') -or
                    $env:UV_PYTHON_PREFERENCE -cne 'only-managed' -or $env:UV_PYTHON_DOWNLOADS -cne 'never' -or
                    $env:PYTHONDONTWRITEBYTECODE -cne '1' -or $env:PYTHONUTF8 -cne '1' -or
                    $env:PYTHONIOENCODING -cne 'utf-8' -or $env:SOURCE_DATE_EPOCH -cne '946684800' -or
                    $env:ASTRBOT_BUILD_DASHBOARD -cne '0') { throw 'Missing controlled frozen Python environment.' }
                if ($Arguments -ccontains '--version') {
                    if ($state.WrongUv) { return 'uv 0.0.0' }
                    return 'uv 0.13.10'
                }
                $phase = if ($Arguments[2] -ceq 'pip') { 'pip ' + $Arguments[3] } else { $Arguments[2] }
                $state.Calls.Add([pscustomobject]@{ Phase = $phase; Arguments = $Arguments })
                if ($Arguments[0] -cne '--no-config' -or $Arguments[1] -cne '--no-cache') { throw 'uv inherited cache or configuration inputs.' }
                if ($phase -ceq $state.Failure) { throw ('Injected Python build failure: ' + $phase) }
                if ($phase -ceq 'venv') {
                    $path = Join-Path $Arguments[-1] 'Scripts/python.exe'
                    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $path))
                    [IO.File]::WriteAllText($path, 'fixture managed Python')
                    $state.BaseMatches = $true
                }
                if ($phase -ceq 'pip install') {
                    $pythonIndex = [Array]::IndexOf($Arguments, '--python') + 1
                    $scripts = Split-Path -Parent $Arguments[$pythonIndex]
                    foreach ($id in @('astrbot', 'maibot')) { [IO.File]::WriteAllText((Join-Path $scripts ($id + '.exe')), ('fixture entry ' + $id)) }
                }
                if ($phase -ceq $state.DriftAt) { $state.Drifted = $true }
                if ($phase -ceq $state.WheelMutation) { [IO.File]::AppendAllText($state.Wheel, 'changed-same-version-wheel') }
                return
            }
            if ($Arguments -ccontains 'requirements') {
                $index = [Array]::IndexOf($Arguments, 'requirements')
                $path = $Arguments[$index + 3]
                [void][IO.Directory]::CreateDirectory((Split-Path -Parent $path))
                [IO.File]::WriteAllText($path, 'fixture==1.0 --hash=sha256:' + ('c' * 64))
                $state.Calls.Add([pscustomobject]@{ Phase = 'requirements'; Arguments = $Arguments })
                if ($state.Failure -ceq 'requirements') { throw 'Injected Python build failure: requirements' }
                if ($state.WheelMutation -ceq 'requirements') { [IO.File]::AppendAllText($state.Wheel, 'changed-same-version-wheel') }
                return
            }
            if ($Arguments -ccontains 'check-installed') {
                $state.Calls.Add([pscustomobject]@{ Phase = 'check-installed'; Arguments = $Arguments })
                if ($Arguments[0] -cne '-I' -or $Arguments[1] -cne '-B') { throw 'Installed probe must isolate configuration without creating bytecode.' }
                if ($state.Failure -ceq 'check-installed') { throw 'Injected Python build failure: check-installed' }
                if ($state.DriftAt -ceq 'check-installed') { $state.Drifted = $true }
                if ($state.WheelMutation -ceq 'check-installed') { [IO.File]::AppendAllText($state.Wheel, 'changed-same-version-wheel') }
                if ($state.WheelMutation -ceq 'dashboard') { [IO.File]::AppendAllText($state.Dashboard, 'changed-dashboard-wheel') }
                return
            }
            throw 'Unexpected frozen Python boundary invocation.'
        }
    } $state
    foreach ($value in @('caller-override', '', $null)) {
        foreach ($name in $environmentNames) { Set-FixtureVariable $name $value }
        $before = @{}
        foreach ($name in $environmentNames) { $before[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
        Reset-FixtureState
        Invoke-QPetSuiteFrozenUv $root 'fixture-uv' '0.13.10' @('pip', 'check', '--python', 'fixture-python')
        Assert-EnvironmentRestored
        $state.Failure = 'pip check'
        Assert-Throws { Invoke-QPetSuiteFrozenUv $root 'fixture-uv' '0.13.10' @('pip', 'check') } 'Injected Python build failure' 'A failing subprocess must escape the frozen wrapper.'
        Assert-EnvironmentRestored
        Reset-FixtureState; $state.WrongUv = $true
        Assert-Throws { Invoke-QPetSuiteFrozenUv $root 'fixture-uv' '0.13.10' @('pip', 'check') } 'exact managed uv' 'An unpinned uv version must be rejected before dependency work.'
        Assert-That ($state.Calls.Count -eq 0) 'No dependency work may run after uv identity fails.'
        Assert-EnvironmentRestored
    }
    Reset-FixtureState
    Invoke-QPetSuiteFrozenWheelBuild $root $repo $fixture $fixture 'fixture-python' '3.12.16' 'fixture-uv' '0.13.10' $fixture $proof
    $buildCall = @($state.Calls | Where-Object Phase -CEQ 'build')[0]
    foreach ($flag in @('--python', '--wheel', '--build-constraints', '--require-hashes', '--require-build-hashes', '--index-url')) {
        Assert-That ($buildCall.Arguments -ccontains $flag) ('Every wheel build must use ' + $flag)
    }
    Assert-That ($buildCall.Arguments -ccontains (Join-Path $repo 'patches/python/build-constraints.lock.txt') -and
        $buildCall.Arguments -ccontains 'https://pypi.org/simple' -and $buildCall.Arguments -ccontains '3.12.16') 'Build constraints, registry and interpreter patch must be explicit.'
    Assert-That ($state.ProofChecks -eq 2) 'Wheel builds must compare the entire dependency proof before and after uv.'
    Reset-FixtureState; $state.Failure = 'build'
    Assert-Throws { Invoke-QPetSuiteFrozenWheelBuild $root $repo $fixture $fixture 'fixture-python' '3.12.16' 'fixture-uv' '0.13.10' $fixture $proof } 'Injected Python build failure' 'Wheel failure must not be reported as success.'
    Assert-EnvironmentRestored
    Reset-FixtureState; $state.DriftAt = 'build'
    Assert-Throws { Invoke-QPetSuiteFrozenWheelBuild $root $repo $fixture $fixture 'fixture-python' '3.12.16' 'fixture-uv' '0.13.10' $fixture $proof } 'dependency inputs' 'Dependency mutation during build must be rejected.'
    Assert-EnvironmentRestored
    $wheel = Join-Path $fixture 'astrbot-4.29.4-py3-none-any.whl'; [IO.File]::WriteAllText($wheel, 'fixture wheel bytes')
    $state.Wheel = $wheel
    $spec = [pscustomobject]@{ python = '3.12.16'; version = '4.29.4' }
    $installArguments = @{ Root = $root; Repository = $repo; Id = 'astrbot'; Spec = $spec; Uv = 'fixture-uv'; UvVersion = '0.13.10'; Python = 'fixture-python'; LocalWheel = $wheel; BuildId = 'fixture-build'; Dependencies = $proof }
    Reset-FixtureState
    $entry = Install-QPetSuiteFrozenPythonComponent @installArguments
    $markerPath = Join-Path $root 'state/installed-astrbot.json'
    $marker = Read-QPetSuiteJson $markerPath
    Assert-That ($marker.dependencyFingerprint -ceq $proof.fingerprint -and $marker.python -ceq $spec.python -and
        $marker.sha256 -ceq (Get-FileHash -LiteralPath $wheel -Algorithm SHA256).Hash.ToLowerInvariant()) 'Success records must bind dependency fingerprint, interpreter patch and actual local wheel hash.'
    $installCall = @($state.Calls | Where-Object Phase -CEQ 'pip install')[0]
    foreach ($flag in @('--require-hashes', '--require-build-hashes', '--no-deps', '--reinstall', '--build-constraints')) {
        Assert-That ($installCall.Arguments -ccontains $flag) ('Runtime installation must use ' + $flag)
    }
    Assert-That (@($state.Calls | Where-Object { $_.Arguments -ccontains 'sync' -or $_.Arguments -ccontains 'uninstall' }).Count -eq 0) 'Managed install must not remove additional plugin distributions.'
    Assert-That (@(Get-ChildItem -LiteralPath (Join-Path $root 'cache') -Filter 'python-*.txt' -File).Count -eq 0) 'Temporary requirements must be cleaned after success.'
    $private = Join-Path $root 'runtime/uv-tools/astrbot/Lib/site-packages/personal_plugin/config.json'
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $private)); [IO.File]::WriteAllText($private, 'private settings')
    Reset-FixtureState
    [void](Install-QPetSuiteFrozenPythonComponent @installArguments)
    Assert-That (($state.Calls.Phase -join ',') -ceq 'check-installed,pip check') 'Cache reuse must actually check installed versions and dependency metadata.'
    Assert-That ([IO.File]::ReadAllText($private) -ceq 'private settings') 'Cache validation must retain private plugin files.'
    $marker.dependencyFingerprint = 'd' * 64; Write-QPetSuiteJson $markerPath $marker
    Reset-FixtureState
    [void](Install-QPetSuiteFrozenPythonComponent @installArguments)
    Assert-That (@($state.Calls | Where-Object Phase -CEQ 'pip install').Count -eq 1) 'A changed dependency proof must not take the cache-hit shortcut.'
    Assert-That ([IO.File]::ReadAllText($private) -ceq 'private settings') 'Dependency reinstall must retain extra user plugin files.'
    foreach ($failure in @('requirements', 'pip install', 'check-installed', 'pip check')) {
        Remove-Item -LiteralPath $markerPath -Force
        Reset-FixtureState; $state.Failure = $failure
        Assert-Throws { Install-QPetSuiteFrozenPythonComponent @installArguments } 'Injected Python build failure' ('Installation must stop at ' + $failure)
        Assert-That (!(Test-Path -LiteralPath $markerPath)) 'Failure must not create a successful installation marker.'
        Assert-That (@(Get-ChildItem -LiteralPath (Join-Path $root 'cache') -Filter 'python-*.txt' -File).Count -eq 0) 'Failure must remove temporary requirements.'
        Assert-That ([IO.File]::ReadAllText($private) -ceq 'private settings') 'Failure must preserve private plugin data.'
        Assert-EnvironmentRestored
        Reset-FixtureState; [void](Install-QPetSuiteFrozenPythonComponent @installArguments)
    }
    Remove-Item -LiteralPath $markerPath -Force
    Reset-FixtureState; $state.BaseMatches = $false
    Assert-Throws { Install-QPetSuiteFrozenPythonComponent @installArguments } 'different base' 'An old interpreter environment must require explicit relocation repair.'
    Assert-That (@($state.Calls | Where-Object Phase -CEQ 'pip install').Count -eq 0) 'Dependencies must not install into an unverified interpreter environment.'
    Reset-FixtureState; $state.DriftAt = 'check-installed'
    $oldEntry = [IO.File]::ReadAllText($entry)
    Assert-Throws { Install-QPetSuiteFrozenPythonComponent @installArguments } 'dependency inputs' 'Inputs drifting before the success record must fail closed.'
    Assert-That (!(Test-Path -LiteralPath $markerPath) -and [IO.File]::ReadAllText($entry) -ceq $oldEntry) 'Failed final validation must not publish a marker or replace the prior launcher.'
    Assert-EnvironmentRestored
    # Change actual wheel bytes after the initial hash, while preserving the
    # selected package/version in subprocess output. Audit records must never
    # claim the old digest for an installation fed new bytes.
    Reset-FixtureState; [void](Install-QPetSuiteFrozenPythonComponent @installArguments)
    $wheelBytes = [IO.File]::ReadAllBytes($wheel)
    foreach ($phase in @('requirements', 'pip install')) {
        $oldMarkerText = [IO.File]::ReadAllText($markerPath)
        $oldEntryBytes = (Get-FileHash -LiteralPath $entry -Algorithm SHA256).Hash
        Reset-FixtureState; $state.WheelMutation = $phase
        $installArguments.BuildId = 'forced-update'
        Assert-Throws { Install-QPetSuiteFrozenPythonComponent @installArguments } 'wheel changed' ('Wheel mutation at ' + $phase + ' must stop success publication.')
        Assert-That ([IO.File]::ReadAllText($markerPath) -ceq $oldMarkerText -and
            (Get-FileHash -LiteralPath $entry -Algorithm SHA256).Hash -ceq $oldEntryBytes) 'A changed wheel must preserve the prior marker and published launcher.'
        Assert-EnvironmentRestored
        [IO.File]::WriteAllBytes($wheel, $wheelBytes)
        $installArguments.BuildId = 'fixture-build'
    }
    Reset-FixtureState; $state.WheelMutation = 'check-installed'
    $oldMarkerText = [IO.File]::ReadAllText($markerPath)
    Assert-Throws { Install-QPetSuiteFrozenPythonComponent @installArguments } 'wheel changed' 'A wheel mutation during cache verification must be rejected.'
    Assert-That ([IO.File]::ReadAllText($markerPath) -ceq $oldMarkerText) 'Cache verification failure must not rewrite a success marker.'
    [IO.File]::WriteAllBytes($wheel, $wheelBytes)
    Reset-FixtureState; $state.DriftAt = 'check-installed'
    Assert-Throws { Install-QPetSuiteFrozenPythonComponent @installArguments } 'dependency inputs' 'Cache verification must recheck the complete dependency proof before returning.'
    Assert-That ([IO.File]::ReadAllText($markerPath) -ceq $oldMarkerText) 'Cache proof drift must preserve the old success marker.'
    Reset-FixtureState
    $launcherBytes = [IO.File]::ReadAllBytes($entry)
    [IO.File]::WriteAllText($entry, 'same-package-altered-launcher')
    Assert-Throws { Install-QPetSuiteFrozenPythonComponent @installArguments } 'console launcher changed' 'A cache hit must verify the actual published console launcher hash.'
    Assert-That ([IO.File]::ReadAllText($markerPath) -ceq $oldMarkerText) 'A modified console launcher must not create a new receipt.'
    [IO.File]::WriteAllBytes($entry, $launcherBytes)
    $dashboard = Join-Path $fixture 'maibot_dashboard-1.10.8-py3-none-any.whl'
    [IO.File]::WriteAllText($dashboard, 'fixture dashboard bytes'); $state.Dashboard = $dashboard
    $maiArguments = @{ Root = $root; Repository = $repo; Id = 'maibot'; Spec = [pscustomobject]@{ python = '3.13.18'; version = '1.4.9' }
        Uv = 'fixture-uv'; UvVersion = '0.13.10'; Python = 'fixture-python'; LocalWheel = $wheel; DashboardWheel = $dashboard; BuildId = 'fixture-build'; Dependencies = $proof }
    Reset-FixtureState; $state.WheelMutation = 'dashboard'
    Assert-Throws { Install-QPetSuiteFrozenPythonComponent @maiArguments } 'wheel changed' 'Dashboard wheel mutation must also stop success publication.'
    Assert-That (!(Test-Path -LiteralPath (Join-Path $root 'state/installed-maibot.json'))) 'A changed Dashboard must not create a successful MaiBot marker.'
    Assert-EnvironmentRestored
    Write-Host ('Frozen Python build boundary checks passed: ' + $script:checks + ' assertions; actual filesystem, mocked dependency subprocesses.')
} finally {
    foreach ($name in $environmentNames) { Set-FixtureVariable $name $original[$name] }
    Remove-Module $module.Name -Force
    Remove-Module $suiteModule.Name -Force
    if (Test-Path -LiteralPath $fixture) { Remove-Item -LiteralPath $fixture -Recurse -Force }
}
