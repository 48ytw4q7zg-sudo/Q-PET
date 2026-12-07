# Frozen Python builds and managed environments. Dot-sourced by QPetSourceBuild.
# User configuration and plugin data live outside these generated program paths.
function Assert-QPetSuitePythonDependencyProof {
    param($Expected, $Actual = $null, [switch]$Compare)
    $fingerprint = Get-QPetSuiteProperty $Expected 'fingerprint'
    if ($fingerprint -isnot [string] -or $fingerprint -cnotmatch '^[a-f0-9]{64}$' -or
        !(Get-QPetSuiteProperty $Expected 'inputs') -or !(Get-QPetSuiteProperty $Expected 'locks')) {
        throw 'The source plan lacks its frozen Python dependency proof.'
    }
    if ($Compare -and ($null -eq $Actual -or
        ($Actual | ConvertTo-Json -Depth 40 -Compress) -cne ($Expected | ConvertTo-Json -Depth 40 -Compress))) {
        throw 'Python dependency inputs or cached proof changed. Rebuild explicitly; no success record was written.'
    }
}

function Get-QPetSuitePythonDependencyProof {
    param([string]$Repository, [string]$Python, [string]$Source)
    $arguments = @((Join-Path $PSScriptRoot 'python_dependencies.py'), 'plan', $Repository)
    if ($Source) { $arguments = @((Join-Path $PSScriptRoot 'python_dependencies.py'), 'verify', $Repository, $Source) }
    $proof = Invoke-QPetSuiteNative $Python $arguments | Out-String | ConvertFrom-Json
    Assert-QPetSuitePythonDependencyProof $proof
    return $proof
}

function Invoke-QPetSuiteFrozenUv {
    param([string]$Root, [string]$Uv, [string]$Version, [string[]]$Arguments)
    # --no-config does not disable UV_*/PIP_* environment overrides. Snapshot
    # and restore all of them, including absent/empty values, at process scope.
    $names = @('UV_PYTHON_INSTALL_DIR', 'UV_PYTHON_PREFERENCE', 'UV_PYTHON_DOWNLOADS',
        'PYTHONPATH', 'PYTHONHOME', 'PYTHONSTARTUP', 'PYTHONDONTWRITEBYTECODE', 'PYTHONUTF8', 'PYTHONIOENCODING',
        'SOURCE_DATE_EPOCH', 'ASTRBOT_BUILD_DASHBOARD')
    $names += @(Get-ChildItem Env: | Where-Object { $_.Name -match '^(UV_|PIP_|PYTHON)' } | ForEach-Object { $_.Name })
    $saved = @{}
    foreach ($name in ($names | Select-Object -Unique)) {
        $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
    }
    try {
        foreach ($name in $saved.Keys) { Set-QPetSuiteBuildProcessVariable $name $null }
        Set-QPetSuiteBuildProcessVariable 'UV_PYTHON_INSTALL_DIR' (Join-Path $Root 'runtime/python')
        Set-QPetSuiteBuildProcessVariable 'UV_PYTHON_PREFERENCE' 'only-managed'
        Set-QPetSuiteBuildProcessVariable 'UV_PYTHON_DOWNLOADS' 'never'
        Set-QPetSuiteBuildProcessVariable 'PYTHONDONTWRITEBYTECODE' '1'
        Set-QPetSuiteBuildProcessVariable 'PYTHONUTF8' '1'
        Set-QPetSuiteBuildProcessVariable 'PYTHONIOENCODING' 'utf-8'
        Set-QPetSuiteBuildProcessVariable 'SOURCE_DATE_EPOCH' '946684800'
        Set-QPetSuiteBuildProcessVariable 'ASTRBOT_BUILD_DASHBOARD' '0'
        $actual = (Invoke-QPetSuiteNative $Uv @('--no-config', '--version') | Out-String).Trim()
        if ($actual -cnotmatch ('^uv ' + [regex]::Escape($Version) + '(?:\s|$)')) {
            throw 'The Python dependency proof requires the exact managed uv version.'
        }
        Invoke-QPetSuiteNative $Uv (@('--no-config', '--no-cache') + $Arguments)
    } finally {
        foreach ($name in $saved.Keys) { Set-QPetSuiteBuildProcessVariable $name $saved[$name] }
    }
}

function Invoke-QPetSuiteFrozenWheelBuild {
    param([string]$Root, [string]$Repository, [string]$Source, [string]$Project,
        [string]$Python, [string]$PythonVersion, [string]$Uv, [string]$UvVersion,
        [string]$Wheels, $Dependencies)
    Assert-QPetSuitePythonDependencyProof $Dependencies (Get-QPetSuitePythonDependencyProof $Repository $Python $Source) -Compare
    Invoke-QPetSuiteFrozenUv $Root $Uv $UvVersion @('build', '--python', $PythonVersion,
        '--wheel', '--out-dir', $Wheels, '--build-constraints', (Join-Path $Repository 'patches/python/build-constraints.lock.txt'),
        '--require-hashes', '--require-build-hashes', '--index-url', 'https://pypi.org/simple', $Project) | Out-Host
    Assert-QPetSuitePythonDependencyProof $Dependencies (Get-QPetSuitePythonDependencyProof $Repository $Python $Source) -Compare
}

function Assert-QPetSuitePythonInstallInputs {
    param([string]$Repository, [string]$Python, $Dependencies,
        [string]$LocalWheel, [string]$WheelHash, [string]$DashboardWheel, [string]$DashboardHash)
    if (!(Test-Path -LiteralPath $LocalWheel -PathType Leaf) -or
        (Get-FileHash -LiteralPath $LocalWheel -Algorithm SHA256).Hash.ToLowerInvariant() -cne $WheelHash -or
        ($DashboardWheel -and (!(Test-Path -LiteralPath $DashboardWheel -PathType Leaf) -or
            (Get-FileHash -LiteralPath $DashboardWheel -Algorithm SHA256).Hash.ToLowerInvariant() -cne $DashboardHash))) {
        throw 'A selected local Python wheel changed during installation or cache verification. No success marker was written.'
    }
    Assert-QPetSuitePythonDependencyProof $Dependencies (Get-QPetSuitePythonDependencyProof $Repository $Python) -Compare
}

function Install-QPetSuiteFrozenPythonComponent {
    param([string]$Root, [string]$Repository, [ValidateSet('astrbot', 'maibot')][string]$Id,
        $Spec, [string]$Uv, [string]$UvVersion, [string]$Python, [string]$LocalWheel,
        [string]$DashboardWheel, [string]$BuildId, $Dependencies)
    Assert-QPetSuitePythonDependencyProof $Dependencies (Get-QPetSuitePythonDependencyProof $Repository $Python) -Compare
    $environment = Assert-QPetSuiteGeneratedPath $Root ('runtime/uv-tools/' + $Id)
    $environmentPython = Join-Path $environment 'Scripts/python.exe'
    $entry = Assert-QPetSuiteGeneratedPath $Root ('runtime/bin/' + $Id + '.exe') -SkipChildren
    $generatedEntry = Join-Path $environment ('Scripts/' + $Id + '.exe')
    $markerPath = Assert-QPetSuiteGeneratedPath $Root ('state/installed-' + $Id + '.json') -SkipChildren
    $marker = Read-QPetSuiteJson $markerPath
    $wheelHash = (Get-FileHash -LiteralPath $LocalWheel -Algorithm SHA256).Hash.ToLowerInvariant()
    $dashboardHash = if ($DashboardWheel) { (Get-FileHash -LiteralPath $DashboardWheel -Algorithm SHA256).Hash.ToLowerInvariant() } else { '' }
    $helper = Join-Path $PSScriptRoot 'python_dependencies.py'
    $selectedWheels = @('--wheel', $LocalWheel)
    if ($DashboardWheel) { $selectedWheels += @('--dashboard-wheel', $DashboardWheel) }
    if ($marker -and (Get-QPetSuiteProperty $marker 'dependencyFingerprint' '') -ceq $Dependencies.fingerprint -and
        (Get-QPetSuiteProperty $marker 'sha256' '') -ceq $wheelHash -and
        (Get-QPetSuiteProperty $marker 'dashboardSha256' '') -ceq $dashboardHash -and
        (Get-QPetSuiteProperty $marker 'buildId' '') -ceq $BuildId -and
        (Test-Path -LiteralPath $entry -PathType Leaf) -and (Test-QPetSuitePythonComponentRuntime $Root $Id $Spec.python)) {
        Invoke-QPetSuiteNative $environmentPython (@('-I', '-B', $helper, 'check-installed', $Repository, $Id, '--platform', 'windows') + $selectedWheels) | Out-Host
        Invoke-QPetSuiteFrozenUv $Root $Uv $UvVersion @('pip', 'check', '--python', $environmentPython) | Out-Host
        Assert-QPetSuitePythonInstallInputs $Repository $Python $Dependencies $LocalWheel $wheelHash $DashboardWheel $dashboardHash
        $launcherHash = Get-QPetSuiteProperty $marker 'launcherSha256' ''
        if ($launcherHash -cnotmatch '^[a-f0-9]{64}$' -or
            (Get-FileHash -LiteralPath $entry -Algorithm SHA256).Hash.ToLowerInvariant() -cne $launcherHash -or
            !(Test-Path -LiteralPath $generatedEntry -PathType Leaf) -or
            (Get-FileHash -LiteralPath $generatedEntry -Algorithm SHA256).Hash.ToLowerInvariant() -cne $launcherHash) {
            throw 'The managed Python console launcher changed. Preserve it and explicitly repair this component.'
        }
        return $entry
    }
    $requirements = Assert-QPetSuiteGeneratedPath $Root ('cache/python-' + $Id + '-' + [guid]::NewGuid().ToString('N') + '.txt') -SkipChildren
    try {
        Invoke-QPetSuiteNative $Python (@($helper, 'requirements', $Repository, $Id, $requirements, '--platform', 'windows') + $selectedWheels) | Out-Host
        if (!(Test-Path -LiteralPath $environmentPython -PathType Leaf)) {
            Invoke-QPetSuiteFrozenUv $Root $Uv $UvVersion @('venv', '--no-project', '--allow-existing', '--python', $Spec.python, $environment) | Out-Host
        }
        if (!(Test-QPetSuitePythonComponentRuntime $Root $Id $Spec.python)) {
            throw 'The existing generated Python environment uses a different base. Repair relocation before installing dependencies.'
        }
        # Do not use pip sync or recreate an existing environment: either would
        # remove user-added plugin distributions. Reinstall only locked entries.
        Invoke-QPetSuiteFrozenUv $Root $Uv $UvVersion @('pip', 'install', '--python', $environmentPython,
            '--require-hashes', '--require-build-hashes', '--no-deps', '--reinstall',
            '--build-constraints', (Join-Path $Repository 'patches/python/build-constraints.lock.txt'),
            '--index-url', 'https://pypi.org/simple', '-r', $requirements) | Out-Host
        Invoke-QPetSuiteNative $environmentPython (@('-I', '-B', $helper, 'check-installed', $Repository, $Id, '--platform', 'windows') + $selectedWheels) | Out-Host
        Invoke-QPetSuiteFrozenUv $Root $Uv $UvVersion @('pip', 'check', '--python', $environmentPython) | Out-Host
        if (!(Test-Path -LiteralPath $generatedEntry -PathType Leaf)) { throw 'The locally built Python wheel did not create its console entry point.' }
        [void](Assert-QPetSuiteGeneratedPath $Root ('runtime/bin/' + $Id + '.exe') -SkipChildren)
        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $entry))
        Assert-QPetSuitePythonInstallInputs $Repository $Python $Dependencies $LocalWheel $wheelHash $DashboardWheel $dashboardHash
        $launcherHash = (Get-FileHash -LiteralPath $generatedEntry -Algorithm SHA256).Hash.ToLowerInvariant()
        Copy-Item -LiteralPath $generatedEntry -Destination $entry -Force
        if ((Get-FileHash -LiteralPath $entry -Algorithm SHA256).Hash.ToLowerInvariant() -cne $launcherHash) {
            throw 'The copied Python console launcher differs from the verified generated entry. No success marker was written.'
        }
        Write-QPetSuiteJson $markerPath @{
            version = $Spec.version; python = $Spec.python; sha256 = $wheelHash; dashboardSha256 = $dashboardHash
            sourceMode = 'Vendor'; buildId = $BuildId; dependencyFingerprint = $Dependencies.fingerprint; launcherSha256 = $launcherHash
            installedAt = [DateTime]::UtcNow.ToString('o')
        }
        return $entry
    } finally {
        if (Test-Path -LiteralPath $requirements) { Remove-Item -LiteralPath $requirements -Force }
    }
}
