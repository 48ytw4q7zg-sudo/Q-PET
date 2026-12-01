[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$module = Import-Module (Join-Path $repo 'tools/suite/QPetSuite.psm1') -Force -PassThru -DisableNameChecking
$fixture = Join-Path ([IO.Path]::GetTempPath()) ('qpet-python-identity-' + [guid]::NewGuid().ToString('N'))
$root = Join-Path $fixture 'suite with spaces'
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
try {
    $manifest = Get-QPetSuiteManifest
    [void][IO.Directory]::CreateDirectory($root)
    & $module {
        $script:PythonIdentityProbeCount = 0
        $script:PythonIdentityCleanInstalls = 0
        function script:Invoke-QPetSuiteNative {
            param([string]$Executable, [string[]]$Arguments)
            if ($Executable -ceq 'fixture-uv') {
                if ($Arguments[0] -ceq '--version') { return 'uv 0.13.10' }
                if ($Arguments[0] -ceq 'python' -and $Arguments[1] -ceq 'install') {
                    $target = $env:UV_PYTHON_INSTALL_DIR
                    if ($Arguments -ccontains '--install-dir') {
                        $target = $Arguments[[Array]::IndexOf($Arguments, '--install-dir') + 1]
                        $script:PythonIdentityCleanInstalls++
                    }
                    foreach ($version in @($Arguments | Where-Object { $_ -match '^3\.\d+\.\d+$' })) {
                        $distribution = Join-Path $target ('cpython-' + $version + '-windows-x86_64-none')
                        if (Test-Path -LiteralPath $distribution) { continue }
                        foreach ($relative in @('python.exe', 'python3.dll', 'Lib/os.py', 'Lib/site.py', 'LICENSE')) {
                            $path = Join-Path $distribution $relative
                            [void][IO.Directory]::CreateDirectory((Split-Path -Parent $path))
                            [IO.File]::WriteAllText($path, ('fixture:' + $version + ':' + $relative))
                        }
                        [void][IO.Directory]::CreateDirectory((Join-Path $distribution 'Lib/site-packages'))
                    }
                    return
                }
                if ($Arguments[0] -ceq 'python' -and $Arguments[1] -ceq 'find') {
                    return (Join-Path $env:UV_PYTHON_INSTALL_DIR ('cpython-' + $Arguments[-1] + '-windows-x86_64-none/python.exe'))
                }
                throw 'Unexpected fixture uv invocation.'
            }
            if ($Arguments[-1] -ceq '--version') {
                $script:PythonIdentityProbeCount++
                if ($Executable -match 'cpython-(3\.\d+\.\d+)-windows') { return ('Python ' + $Matches[1]) }
            }
            throw 'Unexpected Python identity native invocation.'
        }
    }
    $paths = Install-QPetSuitePython $root 'fixture-uv' $manifest
    $layout = Get-QPetSuitePythonIdentityLayout $root $manifest.components.astrbot.python
    $receipt = Read-QPetSuiteJson $layout.receipt -MaxBytes 16MB
    Assert-That ($receipt.fileCount -eq 5 -and $receipt.entries.PSObject.Properties.Name.Count -eq 7) 'Identity must include every file and empty directory.'
    Assert-That ($receipt.pin.uvArchiveSha256 -ceq $manifest.bootstrap.uv.artifact.sha256 -and
        $receipt.pin.archiveSha256 -ceq $manifest.dependencies.python.runtimes.'3.12.16'.sha256) 'Identity must bind the pinned Python and uv archives.'
    Assert-That ($receipt.entries.'python.exe'.type -ceq 'file' -and $receipt.entries.'python.exe'.size -gt 0 -and
        $receipt.entries.'python.exe'.sha256 -match '^[0-9a-f]{64}$') 'Every file must bind its type, length and SHA-256.'
    $proof = Get-QPetSuitePythonIdentityProof $root $manifest
    Assert-That ($proof.runtimes.astrbot.fingerprint -ceq $receipt.fingerprint) 'Build evidence must expose the verified interpreter tree fingerprint.'
    $again = Install-QPetSuitePython $root 'fixture-uv' $manifest
    Assert-That ($again.astrbot -ceq $paths.astrbot) 'Unchanged complete caches must be reused.'
    foreach ($relative in @('python.exe', 'python3.dll', 'Lib/os.py')) {
        $path = Join-Path $layout.target $relative
        $before = [IO.File]::ReadAllBytes($path)
        $changed = [byte[]]$before.Clone(); $changed[0] = $changed[0] -bxor 1
        [IO.File]::WriteAllBytes($path, $changed)
        $probes = & $module { $script:PythonIdentityProbeCount }
        Assert-Throws { Install-QPetSuitePython $root 'fixture-uv' $manifest } 'identity changed' ('Same-version replacement must fail: ' + $relative)
        Assert-That ((& $module { $script:PythonIdentityProbeCount }) -eq $probes) 'Changed interpreter bytes must be rejected before any interpreter executes.'
        [IO.File]::WriteAllBytes($path, $before)
    }
    $missing = Join-Path $layout.target 'Lib/site.py'; $original = [IO.File]::ReadAllBytes($missing)
    [IO.File]::Delete($missing)
    Assert-Throws { Get-QPetSuitePythonIdentityProof $root $manifest } 'file set changed' 'A missing standard library file must fail.'
    [IO.File]::WriteAllBytes($missing, $original)
    $extra = Join-Path $layout.target 'Lib/site-packages/inject.pth'
    [IO.File]::WriteAllText($extra, 'import unsafe')
    Assert-Throws { Install-QPetSuitePython $root 'fixture-uv' $manifest } 'file set changed' 'An additional import hook must fail.'
    Assert-That (Test-Path -LiteralPath $extra) 'Rejection must preserve the unexpected file for inspection.'
    [IO.File]::Delete($extra)
    $extraDirectory = Join-Path $layout.target 'empty-unexpected'
    [void][IO.Directory]::CreateDirectory($extraDirectory)
    Assert-Throws { Get-QPetSuitePythonIdentityProof $root $manifest } 'file set changed' 'An additional empty directory must fail.'
    [IO.Directory]::Delete($extraDirectory)
    $saved = $receipt.pin.uvArchiveSha256
    $receipt.pin.uvArchiveSha256 = '0' * 64
    Write-QPetSuiteJson $layout.receipt $receipt
    Assert-Throws { Install-QPetSuitePython $root 'fixture-uv' $manifest } 'pinned toolchain' 'A receipt from another uv archive must not be reused.'
    $receipt.pin.uvArchiveSha256 = $saved; Write-QPetSuiteJson $layout.receipt $receipt
    $oldFingerprint = $receipt.fingerprint
    $receipt.fingerprint = '0' * 64; Write-QPetSuiteJson $layout.receipt $receipt
    Assert-Throws { Get-QPetSuitePythonIdentityProof $root $manifest } 'fingerprint' 'A corrupt receipt fingerprint must fail.'
    $receipt.fingerprint = $oldFingerprint; Write-QPetSuiteJson $layout.receipt $receipt
    $private = Join-Path $root 'instances/astrbot/data/plugins/personal/config.json'
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $private)); [IO.File]::WriteAllText($private, 'private-settings')
    [IO.File]::Delete($layout.receipt)
    [void](Install-QPetSuitePython $root 'fixture-uv' $manifest)
    Assert-That ((& $module { $script:PythonIdentityCleanInstalls }) -eq 1) 'Legacy adoption requires an independent clean uv install.'
    Assert-That ([IO.File]::ReadAllText($private) -ceq 'private-settings') 'Legacy adoption must preserve personal plugins and data.'
    [IO.File]::Delete($layout.receipt)
    [IO.File]::WriteAllText($extra, 'not-an-official-file')
    Assert-Throws { Install-QPetSuitePython $root 'fixture-uv' $manifest } 'file set changed' 'A missing receipt must never bless a modified old runtime.'
    Assert-That (!(Test-Path -LiteralPath $layout.receipt) -and (Test-Path -LiteralPath $extra)) 'Failed adoption must create no receipt and overwrite no cache bytes.'
    [IO.File]::Delete($extra)
    [void](Install-QPetSuitePython $root 'fixture-uv' $manifest)
    $moved = Join-Path $fixture 'moved suite'
    [IO.Directory]::Move($root, $moved)
    $root = $moved
    $movedProof = Get-QPetSuitePythonIdentityProof $root $manifest
    Assert-That ($movedProof.runtimes.astrbot.fingerprint -ceq $oldFingerprint) 'Relative-path identities must survive whole-directory relocation.'
    $layout = Get-QPetSuitePythonIdentityLayout $root $manifest.components.astrbot.python
    $outside = Join-Path $fixture 'outside.txt'; [IO.File]::WriteAllText($outside, 'outside-sentinel')
    $link = Join-Path $layout.target 'Lib/external.txt'
    $linked = $false
    try { [void](New-Item -ItemType SymbolicLink -Path $link -Target $outside -ErrorAction Stop); $linked = $true }
    catch { Write-Host ('SKIP: symbolic-link creation unavailable: ' + $_.Exception.Message) }
    if ($linked) {
        Assert-Throws { Install-QPetSuitePython $root 'fixture-uv' $manifest } 'link' 'An interpreter-tree symlink must be rejected without following it.'
        Assert-That ([IO.File]::ReadAllText($outside) -ceq 'outside-sentinel') 'An external symlink target must never be changed.'
        [IO.File]::Delete($link)
    }
    $finalProof = Get-QPetSuitePythonIdentityProof $root $manifest
    Assert-That ($finalProof.runtimes.astrbot.fingerprint -ceq $oldFingerprint) 'All negative cases must restore an intact valid fixture.'
    Write-Host ('Python interpreter cache identity checks passed: ' + $script:checks + ' assertions; actual files, mocked uv downloads/version output.')
} finally {
    Remove-Module $module.Name -Force
    if (Test-Path -LiteralPath $fixture) { Remove-Item -LiteralPath $fixture -Recurse -Force }
}
