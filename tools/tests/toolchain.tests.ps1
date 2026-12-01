[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$module = Import-Module (Join-Path $repo 'tools/suite/QPetSuite.psm1') -Force -PassThru -DisableNameChecking
$fixture = Join-Path ([IO.Path]::GetTempPath()) ('qpet-toolchain-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($fixture)

function Assert-That([bool]$Condition, [string]$Message) {
    if (!$Condition) { throw ('FAIL: ' + $Message) }
}
function Assert-Throws([scriptblock]$Action, [string]$Pattern, [string]$Message) {
    try { & $Action | Out-Null } catch {
        if ($_.Exception.Message -notmatch $Pattern) { throw ('FAIL: ' + $Message + ': ' + $_.Exception.Message) }
        return
    }
    throw ('FAIL: ' + $Message)
}

try {
    # These are real ZIPs with local verified download-cache entries. Any call
    # to a moving release index or live checksum table is a regression.
    & $module { function script:Invoke-RestMethod { throw 'Unexpected live release metadata request.' } }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $root = Join-Path $fixture 'suite with spaces'
    [void][IO.Directory]::CreateDirectory((Join-Path $root 'cache'))
    $specs = @{}
    foreach ($id in @('node', 'dotnet', 'uv')) {
        $version = if ($id -eq 'node') { '24.22.3' } elseif ($id -eq 'dotnet') { '10.0.404' } else { '0.13.10' }
        $content = Join-Path $fixture ($id + '-archive')
        $archiveRoot = if ($id -eq 'node') { 'node-v' + $version + '-win-x64' } else { '' }
        $package = if ($archiveRoot) { Join-Path $content $archiveRoot } else { $content }
        foreach ($relative in @(($id + '.exe'), 'helpers/compiler.dll', 'LICENSE')) {
            $path = Join-Path $package $relative
            [void][IO.Directory]::CreateDirectory((Split-Path -Parent $path))
            [IO.File]::WriteAllText($path, ($id + ':' + $relative))
        }
        if ($id -eq 'uv') { [IO.File]::WriteAllText((Join-Path $package 'uvx.exe'), 'uvx-fixture') }
        $filename = $id + '-fixture.zip'
        $archive = Join-Path $root ('cache/' + $filename)
        [IO.Compression.ZipFile]::CreateFromDirectory($content, $archive)
        $algorithm = if ($id -eq 'dotnet') { 'SHA512' } else { 'SHA256' }
        $artifact = @{ kind = 'zip'; url = 'https://nodejs.org/' + $filename; filename = $filename }
        $artifact[$algorithm.ToLowerInvariant()] = (Get-FileHash -LiteralPath $archive -Algorithm $algorithm).Hash.ToLowerInvariant()
        $specs[$id] = [pscustomobject]@{ version = $version; major = [int]$version.Split('.')[0]; artifact = [pscustomobject]$artifact
            entryPoint = $id + '.exe'; requiredFiles = @(($id + '.exe'), 'helpers/compiler.dll'); archiveRoot = $archiveRoot }
    }
    $manifest = [pscustomobject]@{ dependencies = [pscustomobject]$specs; bootstrap = [pscustomobject]@{ uv = $specs.uv } }
    $oldNode = Join-Path $root 'runtime/node/v24.21.0/personal-file.txt'
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $oldNode))
    [IO.File]::WriteAllText($oldNode, 'keep-old-runtime')
    $node = Install-QPetSuiteNode $root $manifest
    $dotnet = Install-QPetSuiteDotnet $root $manifest
    $uv = Install-QPetSuiteUv $root $manifest
    Assert-That ($node -ceq (Join-Path $root 'runtime/node/v24.22.3/node.exe')) 'Node must use the reviewed exact version and existing directory layout.'
    Assert-That ($dotnet -ceq (Join-Path $root 'runtime/dotnet/10.0.404/dotnet.exe')) '.NET must use the reviewed exact SDK and existing directory layout.'
    Assert-That ([IO.File]::ReadAllText($oldNode) -ceq 'keep-old-runtime') 'A new pin must retain old version directories.'
    Assert-That (Test-Path -LiteralPath (Join-Path (Split-Path -Parent $dotnet) 'LICENSE')) 'The complete official toolchain package must be retained.'
    Assert-That ((Install-QPetSuiteNode $root $manifest) -ceq $node) 'A verified cache must work without metadata requests.'
    Assert-That ((Install-QPetSuiteDotnet $root $manifest) -ceq $dotnet) 'A SHA512 SDK receipt must be reusable.'
    Assert-That ((Install-QPetSuiteUv $root $manifest) -ceq $uv) 'The pinned uv binaries and metadata table must be verified on reuse.'
    $uvx = Join-Path (Split-Path -Parent $uv) 'uvx.exe'
    [IO.File]::WriteAllText($uvx, 'modified-same-version')
    Assert-Throws { Install-QPetSuiteUv $root $manifest } 'changed|incomplete' 'A changed uv helper must not be trusted just because its version directory exists.'
    [IO.File]::WriteAllText($uvx, 'uvx-fixture')

    # Earlier installers had no receipt. Verify every distributed file against
    # the pinned archive before adopting that existing directory, never overlay.
    $nodeMarker = Join-Path (Split-Path -Parent $node) '.qpet-runtime.json'
    Remove-Item -LiteralPath $nodeMarker -Force
    $personal = Join-Path (Split-Path -Parent $node) 'personal.txt'
    [IO.File]::WriteAllText($personal, 'keep-extra-file')
    Assert-That ((Install-QPetSuiteNode $root $manifest) -ceq $node) 'An intact legacy exact-version directory should be verified and reused.'
    Assert-That ([IO.File]::ReadAllText($personal) -ceq 'keep-extra-file') 'Legacy verification must not remove extra user files.'
    [IO.File]::WriteAllText($personal, 'keep-personal-change')
    Assert-That ((Install-QPetSuiteNode $root $manifest) -ceq $node) 'Extra personal files must remain outside the official managed file receipt.'
    Remove-Item -LiteralPath $nodeMarker -Force
    $legacyFile = Join-Path (Split-Path -Parent $node) 'LICENSE'
    [IO.File]::WriteAllText($legacyFile, 'modified-old-file')
    Assert-Throws { Install-QPetSuiteNode $root $manifest } 'changed|incomplete|unverified' 'A modified legacy archive file must not be silently blessed.'
    Assert-That ([IO.File]::ReadAllText($legacyFile) -ceq 'modified-old-file' -and !(Test-Path -LiteralPath $nodeMarker)) 'Refusing legacy adoption must leave every old file unchanged.'
    [IO.File]::WriteAllText($legacyFile, 'node:LICENSE')
    [void](Install-QPetSuiteNode $root $manifest)

    $moved = Join-Path $fixture 'moved suite'
    [IO.Directory]::Move($root, $moved)
    $node = Install-QPetSuiteNode $moved $manifest
    $dotnet = Install-QPetSuiteDotnet $moved $manifest
    Assert-That ($node.StartsWith($moved) -and $dotnet.StartsWith($moved)) 'A physically moved verified toolchain must resolve paths at its new root.'
    $sdkNotice = Join-Path (Split-Path -Parent $dotnet) 'LICENSE'
    Remove-Item -LiteralPath $sdkNotice
    Assert-Throws { Install-QPetSuiteDotnet $moved $manifest } 'changed|incomplete' 'Every distributed file must be checked, including files outside requiredFiles.'
    [IO.File]::WriteAllText($sdkNotice, 'dotnet:LICENSE')
    [IO.File]::WriteAllText($dotnet, 'tampered')
    Assert-Throws { Install-QPetSuiteDotnet $moved $manifest } 'changed|incomplete' 'A cached SDK executable changed after verification must fail closed.'
    $invalid = ($manifest | ConvertTo-Json -Depth 12 | ConvertFrom-Json)
    $invalid.dependencies.node.version = '24'
    Assert-Throws { Install-QPetSuiteNode $moved $invalid } 'exact|pinned|version' 'A floating major-only Node version must be rejected.'

    $pinned = Get-QPetSuiteManifest
    $toolchain = Get-QPetSuiteToolchain $pinned
    Assert-That ($toolchain.node -ceq '24.22.3' -and $toolchain.dotnet -ceq '10.0.404' -and
        $toolchain.astrbotPython -ceq '3.12.16' -and $toolchain.maibotPython -ceq '3.13.18') 'The checked-in toolchain must contain the already successful exact versions.'
    $shell = (Get-Process -Id $PID).Path
    $planRoot = Join-Path $fixture 'read only plan'
    foreach ($script in @('Install-QPetSuite.ps1', 'Build-QPetSources.ps1')) {
        $plan = (& $shell -NoProfile -File (Join-Path $repo ('tools/' + $script)) -Root $planRoot -Plan | Out-String) | ConvertFrom-Json
        Assert-That ($LASTEXITCODE -eq 0 -and !$plan.modifiesFiles -and !$plan.performsDownloads -and
            $plan.toolchain.node -ceq '24.22.3' -and $plan.toolchain.maibotPython -ceq '3.13.18' -and
            !(Test-Path -LiteralPath $planRoot)) 'Both planning entry points must show exact pins without downloads or writes.'
    }

    # Exercise the same Python bootstrap used by both entry points. Mock only
    # process output: discovered paths must really exist under the private root.
    $pythonRoot = Join-Path $fixture 'python suite'
    $pythonPaths = @{}
    foreach ($version in @('3.12.16', '3.13.18')) {
        $path = Join-Path $pythonRoot ('runtime/python/cpython-' + $version + '-windows-x86_64-none/python.exe')
        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $path))
        [IO.File]::WriteAllText($path, 'python-fixture')
        $pythonPaths[$version] = $path
    }
    & $module {
        param($Paths)
        $script:TestPythonPaths = $Paths
        $script:TestUvCalls = [Collections.Generic.List[object]]::new()
        $script:TestWrongPython = $false
        $script:TestOutsidePython = $false
        $script:TestWrongUv = $false
        $script:TestWrongSdk = $false
        function script:Invoke-QPetSuiteNative {
            param([string]$Executable, [string[]]$Arguments)
            if ($Executable -ceq 'test-node' -and $Arguments[0] -ceq '--version') { return 'v24.22.3' }
            if ($Executable -ceq 'test-dotnet' -and $Arguments[0] -ceq '--version') {
                if ($script:TestWrongSdk) { return '10.0.405' }
                return '10.0.404'
            }
            if ($Executable -ceq 'test-uv') {
                $script:TestUvCalls.Add($Arguments)
                if ($Arguments[0] -ceq '--version') {
                    if ($script:TestWrongUv) { return 'uv 0.14.0' }
                    return 'uv 0.13.10'
                }
                if ($Arguments[0] -ceq 'python' -and $Arguments[1] -ceq 'install') {
                    if ($Arguments -ccontains '--install-dir') {
                        $stage = $Arguments[[Array]::IndexOf($Arguments, '--install-dir') + 1]
                        $fresh = Join-Path $stage ('cpython-' + $Arguments[-1] + '-windows-x86_64-none/python.exe')
                        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $fresh))
                        [IO.File]::WriteAllText($fresh, 'python-fixture')
                    }
                    return
                }
                if ($Arguments[0] -ceq 'python' -and $Arguments[1] -ceq 'find') {
                    if ($script:TestOutsidePython) { return (Get-Process -Id $PID).Path }
                    return $script:TestPythonPaths[$Arguments[-1]]
                }
                throw ('Unexpected uv invocation: ' + ($Arguments -join ' '))
            }
            if ($Executable -cin $script:TestPythonPaths.Values -and $Arguments[-1] -ceq '--version') {
                if ($script:TestWrongPython) { return 'Python 3.13.19' }
                $version = @($script:TestPythonPaths.Keys | Where-Object { $script:TestPythonPaths[$_] -ceq $Executable })[0]
                return ('Python ' + $version)
            }
            throw 'Unexpected executable in Python bootstrap.'
        }
    } $pythonPaths
    $testPaths = [pscustomobject]@{ node = 'test-node'; dotnet = 'test-dotnet'; uv = 'test-uv' }
    $versions = Get-QPetSuiteInstalledToolchainVersions $testPaths $pinned
    Assert-That ($versions.node -ceq 'v24.22.3' -and $versions.dotnet -ceq '10.0.404') 'Actual executable versions must be checked before source builds.'
    & $module { $script:TestWrongSdk = $true }
    Assert-Throws { Get-QPetSuiteInstalledToolchainVersions $testPaths $pinned } 'dotnet.*pinned' 'An additional SDK selected from an old directory must be rejected before building.'
    & $module { $script:TestWrongSdk = $false }
    $installed = Install-QPetSuitePython $pythonRoot 'test-uv' $pinned
    Assert-That ($installed.astrbot -ceq $pythonPaths['3.12.16'] -and $installed.maibot -ceq $pythonPaths['3.13.18']) 'Both actual Python runtimes must match the exact lock.'
    $installCall = & $module { @($script:TestUvCalls | Where-Object { $_[0] -ceq 'python' -and $_[1] -ceq 'install' -and $_ -ccontains '3.12.16' -and $_ -ccontains '3.13.18' })[0] }
    Assert-That ($installCall -contains '3.12.16' -and $installCall -contains '3.13.18' -and
        $installCall -notcontains '3.12' -and $installCall -notcontains '3.13') 'Python installation must never resolve a floating minor version.'
    & $module { $script:TestWrongPython = $true }
    Assert-Throws { Install-QPetSuitePython $pythonRoot 'test-uv' $pinned } 'version|expected|pinned' 'Discovery of a different actual Python patch must be rejected.'
    & $module { $script:TestWrongPython = $false; $script:TestOutsidePython = $true }
    Assert-Throws { Install-QPetSuitePython $pythonRoot 'test-uv' $pinned } 'private|escaped' 'Discovery must never select an external interpreter.'
    & $module { $script:TestOutsidePython = $false; $script:TestWrongUv = $true }
    Assert-Throws { Install-QPetSuitePython $pythonRoot 'test-uv' $pinned } 'uv|pinned' 'Python downloads must use the reviewed uv metadata table.'

    # Run the real component installer function without executing its script's
    # top-level installer. An unchanged Release wheel must not hide an old venv.
    $tokens = $null; $parseErrors = $null
    $ast = [Management.Automation.Language.Parser]::ParseFile((Join-Path $repo 'tools/Install-QPetSuite.ps1'), [ref]$tokens, [ref]$parseErrors)
    $componentFunction = $ast.Find({ param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -ceq 'Install-PythonComponent' }, $false)
    . ([scriptblock]::Create($componentFunction.Extent.Text))
    $Root = Join-Path $fixture 'release-cache'
    $SourceMode = 'Release'
    $entry = Join-Path $Root 'runtime/bin/maibot.exe'
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $entry))
    [IO.File]::WriteAllText($entry, 'old-launcher')
    $venvPython = Join-Path $Root 'runtime/uv-tools/maibot/Scripts/python.exe'
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $venvPython))
    [IO.File]::WriteAllText($venvPython, 'old-venv-fixture')
    $componentBase = Join-Path $Root 'runtime/python/cpython-3.13.18-windows-x86_64-none/python.exe'
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $componentBase))
    [IO.File]::WriteAllText($componentBase, 'private-base-fixture')
    $script:componentInstalls = 0
    function Get-ComponentMarker { return [pscustomobject]@{ sha256 = ('a' * 64); buildId = '' } }
    function Get-QPetSuiteDownload { return 'verified-wheel-fixture.whl' }
    function Invoke-QPetSuiteNative {
        param([string]$Executable, [string[]]$Arguments)
        if ($Executable -cne 'test-uv' -or $Arguments[0] -cne 'tool' -or $Arguments -cnotcontains '3.13.18') { throw 'Unexpected component reinstall.' }
        $script:componentInstalls++
        & $module { $script:TestComponentVersion = '3.13.18' }
    }
    & $module {
        param($Path, $Base)
        $script:TestComponentPython = $Path
        $script:TestComponentBase = $Base
        $script:TestComponentExternal = $false
        $script:TestComponentVersion = '3.13.17'
        function script:Invoke-QPetSuiteNative {
            param([string]$Executable, [string[]]$Arguments)
            if ($Executable -cne $script:TestComponentPython -or $Arguments[0] -cne '-I' -or $Arguments[1] -cne '-B' -or $Arguments[2] -cne '-c') { throw 'Unexpected venv version probe.' }
            $script:TestComponentProbe = $Arguments[3]
            $base = if ($script:TestComponentExternal) { (Get-Process -Id $PID).Path } else { $script:TestComponentBase }
            return (@{ version = $script:TestComponentVersion; prefix = Split-Path -Parent (Split-Path -Parent $Executable); base = $base } | ConvertTo-Json)
        }
    } $venvPython $componentBase
    & $module { $script:TestComponentVersion = '3.13.18'; $script:TestComponentExternal = $true }
    Assert-That (!(Test-QPetSuitePythonComponentRuntime $Root 'maibot' '3.13.18')) 'A private venv launcher must not reuse a same-version base outside this suite.'
    & $module { $script:TestComponentVersion = '3.13.17'; $script:TestComponentExternal = $false }
    $componentSpec = [pscustomobject]@{ version = '1.4.9'; python = '3.13.18'; artifact = [pscustomobject]@{ sha256 = ('a' * 64); url = 'https://files.pythonhosted.org/fixture.whl'; filename = 'fixture.whl' } }
    [void](Install-PythonComponent 'maibot' $componentSpec 'test-uv')
    Assert-That ($script:componentInstalls -eq 1) 'An old Release venv must be rebuilt even when the wheel hash and launcher are unchanged.'
    [void](Install-PythonComponent 'maibot' $componentSpec 'test-uv')
    Assert-That ($script:componentInstalls -eq 1) 'An actual matching component venv should be reused.'
    # Do not mock the native boundary here. Windows PowerShell 5.1 always uses
    # legacy quoting; PowerShell 7 can reproduce it on every CI operating system.
    $nativePython = Get-Command python -ErrorAction SilentlyContinue
    if (!$nativePython) { $nativePython = Get-Command python3 -ErrorAction Stop }
    $actualProbe = & $module { $script:TestComponentProbe }
    $oldPassing = Get-Variable PSNativeCommandArgumentPassing -ErrorAction SilentlyContinue
    $savedPassing = if ($oldPassing) { $oldPassing.Value } else { $null }
    try {
        $PSNativeCommandArgumentPassing = 'Legacy'
        $resultText = (& $nativePython.Source -I -B -c $actualProbe | Out-String).Trim()
        Assert-That ($LASTEXITCODE -eq 0) 'The real Python venv probe must survive Windows PowerShell legacy native quoting.'
        $result = $resultText | ConvertFrom-Json
        Assert-That ($result.version -match '^3\.[0-9]+\.[0-9]+$' -and $result.prefix -and $result.base) 'The real version probe must return its expected JSON fields.'
    } finally {
        if ($oldPassing) { $PSNativeCommandArgumentPassing = $savedPassing }
        else { Remove-Variable PSNativeCommandArgumentPassing -ErrorAction SilentlyContinue }
    }
    Write-Host 'Toolchain pinning, legacy retention, relocation and Python selection checks passed.'
} finally {
    Remove-Module $module.Name -Force
    if (Test-Path -LiteralPath $fixture) { Remove-Item -LiteralPath $fixture -Recurse -Force }
}
