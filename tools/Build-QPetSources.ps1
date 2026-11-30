[CmdletBinding()]
param([string]$Root, [switch]$Plan, [switch]$Force)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
Import-Module (Join-Path $PSScriptRoot 'suite/QPetSuite.psm1') -Force -DisableNameChecking
Import-Module (Join-Path $PSScriptRoot 'suite/QPetSourceBuild.psm1') -Force -DisableNameChecking
if ([string]::IsNullOrWhiteSpace($Root)) { $Root = Join-Path $repo '.runtime/suite' }
$Root = Resolve-QPetSuiteRoot $Root
$manifest = Get-QPetSuiteManifest
$lock = $null
try {
    $vendors = @('llbot-core', 'llbot-ntqq', 'llbot-onebot11', 'astrbot', 'maibot', 'maibot-onebot')
    foreach ($directory in $vendors) {
        if (!(Test-Path -LiteralPath (Join-Path $repo ('vendor/' + $directory)) -PathType Container)) {
            throw ('Missing vendored source: ' + $directory + '. Download the complete repository, not only the installer script.')
        }
    }
    if ($Plan) {
        [pscustomobject]@{ schemaVersion = 1; mode = 'plan'; sourceMode = 'Vendor'; root = $Root; repo = $repo
            modifiesFiles = $false; performsDownloads = $false; sources = $vendors
            steps = @('Prepare managed Node 24, MinGit, uv/Python, Yarn, pnpm and Bun',
                'Fingerprint and stage the six vendored sources under .runtime/build',
                'Verify and restore the official NTQQ native bundle',
                'Build LLBot core, WebUI and both plugins from local source',
                'Build AstrBot and MaiBot dashboards and local Python wheels',
                'Verify bundled dashboards and write artifact checksums') } | ConvertTo-Json -Depth 8
        exit 0
    }
    Assert-QPetSuiteWindows
    Initialize-QPetSuiteRoot $Root
    $lock = Enter-QPetSuiteLock $Root
    Set-QPetSuiteEnvironment $Root $null
    $uv = Install-QPetSuiteUv $Root $manifest
    $node = Install-QPetSuiteNode $Root
    $git = Install-QPetSuiteGit $Root $manifest
    $paths = [pscustomobject]@{ uv = $uv; node = $node; git = $git }
    Set-QPetSuiteEnvironment $Root ([pscustomobject]@{ paths = $paths })
    Invoke-QPetSuiteNative $uv @('python', 'install', '--no-bin', '--no-registry', '3.12', '3.13') | Out-Host
    $python = (Invoke-QPetSuiteNative $uv @('python', 'find', '--system', '3.13') | Out-String).Trim()
    if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Managed Python 3.13 was not found.' }
    $pythonRoot = [IO.Path]::GetFullPath((Join-Path $Root 'runtime/python')).TrimEnd('\', '/')
    if (!$python.StartsWith($pythonRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Python discovery escaped the private suite runtime. No external interpreter was used.'
    }
    $paths | Add-Member -NotePropertyName python -NotePropertyValue $python
    Build-QPetSuiteSources $Root $repo $paths $manifest -Force:$Force | ConvertTo-Json -Depth 15
} catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }
finally { if ($lock) { $lock.Dispose() } }
