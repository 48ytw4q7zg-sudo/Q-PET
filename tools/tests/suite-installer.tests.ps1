[CmdletBinding()]
param([switch]$WindowsLifecycle)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$module = Import-Module (Join-Path $repo 'tools\suite\QPetSuite.psm1') -Force -PassThru -DisableNameChecking
Import-Module (Join-Path $repo 'tools/suite/QPetSourceBuild.psm1') -Force -DisableNameChecking
$testRoot = Join-Path ([IO.Path]::GetTempPath()) ('qpet-suite-tests-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($testRoot)

function Assert-That([bool]$Condition, [string]$Message) {
    if (!$Condition) { throw ('FAIL: ' + $Message) }
}

function Assert-Throws([scriptblock]$Action, [string]$Message) {
    $threw = $false
    try { & $Action } catch { $threw = $true }
    Assert-That $threw $Message
}

try {
    # The user can preview on a fresh machine without touching the chosen root.
    $planRoot = Join-Path $testRoot 'plan folder with spaces'
    $shell = (Get-Process -Id $PID).Path
    & $shell -NoProfile -File (Join-Path $repo 'tools/tests/toolchain.tests.ps1')
    Assert-That ($LASTEXITCODE -eq 0) 'Pinned toolchains must survive cache reuse, legacy verification and relocation without version drift.'
    & $shell -NoProfile -File (Join-Path $repo 'tools/tests/python-identity.tests.ps1')
    Assert-That ($LASTEXITCODE -eq 0) 'Complete Python cache identity must reject same-version replacements and preserve private data.'
    & $shell -NoProfile -File (Join-Path $repo 'tools/tests/python-build.tests.ps1')
    Assert-That ($LASTEXITCODE -eq 0) 'Frozen Python builds must validate hashes and inputs while preserving plugin packages and caller configuration.'
    & $shell -NoProfile -File (Join-Path $repo 'tools/tests/llbot-dependencies.tests.ps1')
    Assert-That ($LASTEXITCODE -eq 0) 'Frozen LLBot dependency inputs, process failures and cache proofs must be enforced without changing personal files.'
    $planText = & $shell -NoProfile -File (Join-Path $repo 'tools\Install-QPetSuite.ps1') -Root $planRoot -Plan -NoStart
    Assert-That ($LASTEXITCODE -eq 0) 'Plan should succeed.'
    $plan = ($planText | Out-String) | ConvertFrom-Json
    Assert-That (!$plan.modifiesFiles -and !$plan.performsDownloads -and !$plan.startAfterInstall) 'Plan flags must match actual behavior.'
    Assert-That (!(Test-Path -LiteralPath $planRoot)) 'Plan must not create the runtime directory.'
    Assert-That (@($plan.components).Count -eq 6) 'All six pinned components must be in the plan.'
    Assert-That ($plan.sourceMode -ceq 'Vendor') 'A fresh install must use local vendored source by default.'
    Assert-That (@($plan.diagnostics.missingSourcePaths).Count -eq 0 -and !$plan.diagnostics.existingSuiteInstallRecord) 'Plan must identify a complete source checkout and unused suite directory.'
    Assert-That (@($plan.optionalQQPrerequisites).Count -eq 2 -and @($plan.prerequisites).Count -eq 1) 'QQ setup must not be listed as a prerequisite for desktop chat.'
    $existing = Join-Path $testRoot 'existing'
    $fixtureHome = Join-Path $testRoot 'desktop home'
    $outside = Join-Path $testRoot 'outside-data-dir'
    $record = Join-Path $existing 'state/install.json'
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $record))
    [void][IO.Directory]::CreateDirectory($fixtureHome)
    Set-Content -LiteralPath $record -Encoding ASCII -Value '{"privateFixture":"do-not-print"}'
    $beforeHash = (Get-FileHash -LiteralPath $record -Algorithm SHA256).Hash
    $oldDataOverride = $env:Q_PET_DATA_DIR
    try {
        $env:Q_PET_DATA_DIR = $outside
        $checkedText = (& $shell -NoProfile -File (Join-Path $repo 'tools/Install-QPetSuite.ps1') -Root $existing -QPetHome $fixtureHome -Plan -NoStart | Out-String)
        $checked = $checkedText | ConvertFrom-Json
        Assert-That ($LASTEXITCODE -eq 0 -and $checked.diagnostics.existingSuiteInstallRecord -and
            $checked.diagnostics.existingQPetHome -and $checked.diagnostics.externalDataDirectoryConfigured -and
            ($checked.diagnostics.warnings -contains 'external-data-directory-not-supported-by-whole-suite-update')) 'Plan must flag an existing installation and a separate data directory.'
        Assert-That (!$checkedText.Contains('do-not-print') -and !$checkedText.Contains('outside-data-dir') -and
            ((Get-FileHash -LiteralPath $record -Algorithm SHA256).Hash -ceq $beforeHash) -and
            !(Test-Path -LiteralPath $outside)) 'Plan must not disclose or modify private data.'
        $env:Q_PET_DATA_DIR = $fixtureHome + [IO.Path]::DirectorySeparatorChar
        $same = (& $shell -NoProfile -File (Join-Path $repo 'tools/Install-QPetSuite.ps1') -Root $existing -QPetHome $fixtureHome -Plan | Out-String) | ConvertFrom-Json
        Assert-That (!$same.diagnostics.externalDataDirectoryConfigured) 'The same home with a trailing separator is not external.'
    } finally { $env:Q_PET_DATA_DIR = $oldDataOverride }
    $candidatePlan = (& $shell -NoProfile -File (Join-Path $repo 'tools/Install-QPetSuite.ps1') -Root $planRoot -Plan -NoStart -SkipQPet -NoBind | Out-String) | ConvertFrom-Json
    Assert-That ($LASTEXITCODE -eq 0 -and !$candidatePlan.qpet -and !$candidatePlan.startAfterInstall) 'A staged candidate must disable Q-PET publication and process start.'
    $savedErrorPreference = $ErrorActionPreference
    try {
        # Windows PowerShell turns native stderr into error records before the
        # expected nonzero exit can be asserted. Limit that behavior to this call.
        $ErrorActionPreference = 'Continue'
        $noBindFailureText = (& $shell -NoProfile -File (Join-Path $repo 'tools/Install-QPetSuite.ps1') -Root $planRoot -Plan -NoBind 2>&1 | Out-String)
        $noBindExitCode = $LASTEXITCODE
    } finally { $ErrorActionPreference = $savedErrorPreference }
    Assert-That ($noBindExitCode -ne 0 -and $noBindFailureText.Contains('-NoBind requires -SkipQPet and -NoStart.') -and
        !(Test-Path -LiteralPath $planRoot)) 'NoBind must reject any installer that can publish or start Q-PET.'
    $programStage = (& $shell -NoProfile -File (Join-Path $repo 'tools/Install-QPetSuite.ps1') -Root $planRoot -Plan -NoStart -NoBind -StageQPet | Out-String) | ConvertFrom-Json
    Assert-That ($LASTEXITCODE -eq 0 -and $programStage.qpet -and $programStage.stagesQPet -and !$programStage.publishesQPet -and
        !$programStage.bindsUserHome -and !$programStage.startAfterInstall -and !$programStage.modifiesFiles -and !$programStage.performsDownloads -and
        $programStage.programRoot -ceq (Join-Path $planRoot 'qpet-program') -and !(Test-Path -LiteralPath $planRoot)) 'An isolated program stage must include Q-PET without publishing its home, entry points, processes or shortcuts.'
    foreach ($invalidStage in @(@('-StageQPet'), @('-StageQPet','-NoBind'), @('-StageQPet','-NoStart'), @('-StageQPet','-NoBind','-NoStart','-SkipQPet'))) {
        $savedErrorPreference = $ErrorActionPreference
        try {
            $ErrorActionPreference = 'Continue'
            $invalidText = (& $shell -NoProfile -File (Join-Path $repo 'tools/Install-QPetSuite.ps1') -Root $planRoot -Plan @invalidStage 2>&1 | Out-String)
            $invalidExit = $LASTEXITCODE
        } finally { $ErrorActionPreference = $savedErrorPreference }
        Assert-That ($invalidExit -ne 0 -and $invalidText.Contains('Q-PET program staging requires -NoBind and -NoStart.') -and
            !(Test-Path -LiteralPath $planRoot)) 'Program staging must reject every combination that binds, starts, or excludes Q-PET.'
    }
    $buildPlan = (& $shell -NoProfile -File (Join-Path $repo 'tools/Build-QPetSources.ps1') -Root $planRoot -Plan | Out-String) | ConvertFrom-Json
    Assert-That (!$buildPlan.modifiesFiles -and !$buildPlan.performsDownloads -and !(Test-Path -LiteralPath $planRoot)) 'Build planning must not create files or download tools.'

    # Run the actual environment initializer in a child process so its private
    # cache/runtime variables do not leak into unrelated tests.
    $environmentProbe = Join-Path $testRoot 'environment-probe.ps1'
    @'
param([string]$ModulePath, [string]$Root)
Import-Module $ModulePath -Force -DisableNameChecking
$env:PYTHONUTF8 = '0'
$env:PYTHONIOENCODING = 'cp1252'
Set-QPetSuiteEnvironment $Root $null
if ($env:PYTHONUTF8 -cne '1' -or $env:PYTHONIOENCODING -cne 'utf-8') { throw 'Managed Python must use UTF-8.' }
if ($env:UV_MANAGED_PYTHON -cne '1') { throw 'The suite must not select an external Python environment.' }
if (Test-Path -LiteralPath $Root) { throw 'Preparing the environment must not create runtime files.' }
$env:PATH = 'unrelated-global-tools'
$git = Join-Path $Root 'runtime/git/fixture/cmd/git.exe'
$ffmpeg = Join-Path $Root 'runtime/ffmpeg/fixture/bin/ffmpeg.exe'
$ffprobe = Join-Path $Root 'runtime/ffmpeg/fixture/bin/ffprobe.exe'
Set-QPetSuiteEnvironment $Root ([pscustomobject]@{ paths = [pscustomobject]@{ git = $git; ffmpeg = $ffmpeg; ffprobe = $ffprobe } })
$segments = @($env:PATH -split [regex]::Escape([string][IO.Path]::PathSeparator))
if ($segments[1] -cne (Split-Path -Parent $git) -or $segments[2] -cne (Split-Path -Parent $ffmpeg)) {
    throw 'Managed Git and media helpers must take precedence over global tools for all children.'
}
if (@($segments | Where-Object { $_ -ceq (Split-Path -Parent $ffmpeg) }).Count -ne 1) {
    throw 'FFmpeg and ffprobe must share one PATH entry.'
}
'@ | Set-Content -LiteralPath $environmentProbe -Encoding ASCII
    & $shell -NoProfile -File $environmentProbe -ModulePath (Join-Path $repo 'tools/suite/QPetSuite.psm1') -Root $planRoot
    Assert-That ($LASTEXITCODE -eq 0) 'Python startup must support Unicode on non-Chinese Windows consoles.'

    # A real controller copy must exclude ignored former installs and secrets,
    # rather than trusting gitignore (Copy-Item does not consult it).
    $copySource = Join-Path $testRoot 'controller source'
    foreach ($relative in @('tools/Install-QPetSuite.ps1', 'tools/Start-QPetSuite.ps1', 'tools/Stop-QPetSuite.ps1',
        'tools/Get-QPetSuiteStatus.ps1', 'tools/Set-QPetSuiteStartup.ps1', 'tools/suite/configure.py', 'tools/Update-QPetSuite.ps1',
        'tools/upstream/local_update.py', 'tools/upstream/local_runtime.ps1', 'tools/upstream/__pycache__/private.pyc', 'tools/release_request.py', 'tools/source_redactions.py',
        'deploy/components.lock.json', 'deploy/suite.example.json', 'deploy/upstream-policy.json',
        'third_party/upstream-status.json', 'deploy/local/secret.txt', 'deploy/suite.json',
        'tools/suite/__pycache__/private.pyc', 'integrations/bridge/plugin.py', 'integrations/bridge/__pycache__/private.pyc')) {
        $fixture = Join-Path $copySource $relative
        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $fixture))
        [IO.File]::WriteAllText($fixture, 'fixture')
    }
    $copyTarget = Join-Path $testRoot 'controller target'
    Copy-QPetSuiteController $copyTarget $copySource
    Assert-That (Test-Path -LiteralPath (Join-Path $copyTarget 'control/integrations/bridge/plugin.py')) 'The bridge source must be deployed.'
    Assert-That (Test-Path -LiteralPath (Join-Path $copyTarget 'control/deploy/upstream-policy.json')) 'The read-only panel must receive the locked upstream policy.'
    Assert-That (Test-Path -LiteralPath (Join-Path $copyTarget 'control/third_party/upstream-status.json')) 'The installation baseline report must remain available offline.'
    Assert-That (Test-Path -LiteralPath (Join-Path $copyTarget 'control/tools/upstream/local_update.py')) 'The installed controller must carry its detached updater.'
    Assert-That (Test-Path -LiteralPath (Join-Path $copyTarget 'control/tools/source_redactions.py')) 'The installed controller must carry its source redaction verifier.'
    Assert-That ([IO.File]::ReadAllText((Join-Path $copyTarget 'control/tools/source_redactions.py')) -ceq 'fixture') 'The installed controller must carry its source-redaction validator unchanged.'
    Assert-That ([IO.File]::ReadAllText((Join-Path $copyTarget 'control/tools/release_request.py')) -ceq 'fixture') 'The installed controller must retain its release evidence client unchanged.'
    foreach ($relative in @('deploy/local', 'deploy/suite.json', 'tools/suite/__pycache__', 'tools/upstream/__pycache__', 'integrations/bridge/__pycache__')) {
        Assert-That (!(Test-Path -LiteralPath (Join-Path $copyTarget ('control/' + $relative)))) 'Private/ignored data must never be copied into the controller.'
    }
    $anchorFixture = Join-Path $testRoot 'update anchor'
    $generationId = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    $generationFixture = Join-Path $anchorFixture ('updates/' + $generationId + '/suite')
    $homeFixture = Join-Path $testRoot 'update home'
    Write-QPetSuiteJson (Join-Path $anchorFixture 'state/install.json') @{ root = $anchorFixture; qpetHome = $homeFixture }
    Write-QPetSuiteJson (Join-Path $generationFixture 'state/install.json') @{ root = $generationFixture; qpetHome = $homeFixture; localUpdateRoot = $anchorFixture }
    Write-QPetSuiteJson (Join-Path $generationFixture 'state/local-upstream-owner.json') @{ schemaVersion = 1; anchorRoot = $anchorFixture; generation = $generationId }
    Write-QPetSuiteJson (Join-Path $anchorFixture 'state/local-upstream-active.json') @{ schemaVersion = 1; anchorRoot = $anchorFixture;
        activeRoot = $generationFixture; qpetHome = $homeFixture; generation = $generationId; sourceCommit = ('a' * 40) }
    Assert-That ((Resolve-QPetSuiteRoot $anchorFixture) -ceq $generationFixture) 'Existing launchers must select the committed active generation.'
    Assert-That ((Resolve-QPetSuiteRoot $generationFixture) -ceq $generationFixture) 'Generation entry points must preserve the stable anchor.'
    Assert-That ((Resolve-QPetSuiteRoot $anchorFixture -IgnoreActivation) -ceq $anchorFixture) 'Isolated installers must never follow an active pointer.'
    Assert-That ((Get-QPetSuiteAnchorRoot $generationFixture) -ceq $anchorFixture) 'Generation ownership must bind the original installation.'
    Remove-Item -LiteralPath (Join-Path $generationFixture 'state/local-upstream-owner.json')
    Assert-Throws { Resolve-QPetSuiteRoot $anchorFixture } 'An activation without proven generation ownership must be rejected.'
    $gitPath = (Get-Command git -ErrorAction Stop).Source
    $provenanceRoot = Join-Path $testRoot 'source provenance'
    [void][IO.Directory]::CreateDirectory($provenanceRoot)
    $zipProvenance = Get-QPetSuiteSourceProvenance $provenanceRoot $gitPath
    Assert-That ($zipProvenance.commit -ceq '' -and $null -eq $zipProvenance.dirty) 'A ZIP without Git metadata must report an unknown commit.'
    Invoke-QPetSuiteNative $gitPath @('-C', $provenanceRoot, 'init', '-q') | Out-Null
    [IO.File]::WriteAllText((Join-Path $provenanceRoot 'source.txt'), 'source')
    Invoke-QPetSuiteNative $gitPath @('-C', $provenanceRoot, 'add', '--', 'source.txt') | Out-Null
    Invoke-QPetSuiteNative $gitPath @('-C', $provenanceRoot, '-c', 'user.name=Q-PET fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture') | Out-Null
    $cleanProvenance = Get-QPetSuiteSourceProvenance $provenanceRoot $gitPath
    Assert-That ($cleanProvenance.commit -cmatch '^[a-f0-9]{40}$' -and $cleanProvenance.dirty -eq $false) 'Source installation must report its real clean Git commit.'
    [IO.File]::AppendAllText((Join-Path $provenanceRoot 'source.txt'), ' changed')
    $dirtyProvenance = Get-QPetSuiteSourceProvenance $provenanceRoot $gitPath
    Assert-That ($dirtyProvenance.commit -ceq $cleanProvenance.commit -and $dirtyProvenance.dirty -eq $true) 'Modified source must not masquerade as a pristine commit.'
    $nestedZip = Join-Path $provenanceRoot 'unpacked-zip'
    [void][IO.Directory]::CreateDirectory($nestedZip)
    Assert-That ((Get-QPetSuiteSourceProvenance $nestedZip $gitPath).commit -ceq '') 'A ZIP nested under another checkout must not inherit the parent HEAD.'
    # Both bridges must be physically present where the upstream plugin loaders
    # scan, and reinstalling must retain their instance-owned data.
    $bridgeRoot = Join-Path $testRoot 'bridge deployment'
    $bridges = Install-QPetSuiteBridges $bridgeRoot $repo
    Assert-That (Test-Path -LiteralPath (Join-Path $bridges.maibotBridge '_manifest.json')) 'MaiBot must receive the real bridge manifest.'
    Assert-That (Test-Path -LiteralPath (Join-Path $bridges.astrbotBridge 'main.py')) 'AstrBot must receive the real Q-PET tools.'
    $privatePluginData = Join-Path $bridges.maibotBridge 'user-state.txt'
    [IO.File]::WriteAllText($privatePluginData, 'retain this state')
    Install-QPetSuiteBridges $bridgeRoot $repo | Out-Null
    Assert-That ([IO.File]::ReadAllText($privatePluginData) -ceq 'retain this state') 'Reinstall must retain plugin-created data.'
    Remove-Item -LiteralPath (Join-Path $bridges.maibotBridge '.qpet-managed.json') -Force
    Assert-Throws { Install-QPetSuiteBridges $bridgeRoot $repo } 'An unmanaged plugin directory must not be overwritten.'

    $manifest = Get-QPetSuiteManifest
    Assert-That ($manifest.components.llbot.artifact.sha256.Length -eq 64) 'The pinned LLBot download must be verified.'
    Assert-Throws { Assert-QPetSuiteDownloadUrl 'http://github.com/example.zip' } 'Plain HTTP must be rejected.'
    Assert-Throws { Assert-QPetSuiteDownloadUrl 'https://github.com.example.test/example.zip' } 'Lookalike hosts must be rejected.'
    Assert-Throws { Assert-QPetSuiteDownloadUrl 'https://token@github.com/example.zip' } 'Embedded credentials must be rejected.'

    # A verified cache hit must not need network access; a malformed checksum is rejected before download.
    $cacheRoot = Join-Path $testRoot 'cached'
    [void][IO.Directory]::CreateDirectory((Join-Path $cacheRoot 'cache'))
    $cachedFile = Join-Path $cacheRoot 'cache\fixture.zip'
    [IO.File]::WriteAllText($cachedFile, 'verified cached bytes')
    $hash = (Get-FileHash -LiteralPath $cachedFile -Algorithm SHA256).Hash
    $result = Get-QPetSuiteDownload $cacheRoot 'https://github.com/fixture/fixture.zip' 'fixture.zip' $hash
    Assert-That ($result -eq $cachedFile) 'A valid cached artifact must be reused.'
    Assert-Throws { Get-QPetSuiteDownload $cacheRoot 'https://github.com/fixture/fixture.zip' 'fixture.zip' 'bad-hash' } 'Missing checksums must fail before downloading.'
    Assert-Throws { Get-QPetSuiteDownload $cacheRoot 'https://github.com/fixture/fixture.zip' '../escape.zip' $hash } 'Download paths must be confined to the cache.'

    # .NET Framework in Windows PowerShell 5.1 requires both assemblies. Exercise
    # a valid ZIP first so a loader/API error cannot make every rejection test pass.
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $validArchive = Join-Path $testRoot 'normal.zip'
    $zip = [IO.Compression.ZipFile]::Open($validArchive, [IO.Compression.ZipArchiveMode]::Create)
    try {
        [void]$zip.CreateEntry('nested/')
        $entry = $zip.CreateEntry('nested/fixture.txt')
        $writer = [IO.StreamWriter]::new($entry.Open())
        try { $writer.Write('verified normal archive') } finally { $writer.Dispose() }
    } finally { $zip.Dispose() }
    $validTarget = Join-Path $testRoot 'normal archive output'
    Expand-QPetSuiteZip $validArchive $validTarget
    Assert-That ([IO.File]::ReadAllText((Join-Path $validTarget 'nested\fixture.txt')) -ceq 'verified normal archive') 'Normal ZIP files must extract successfully.'

    # Install from a verified local cache on both platforms. The complete
    # package (helpers, DLLs, licenses) must survive installation and relocation,
    # not just the top-level executable. No network or executable fixture runs.
    $nativeRoot = Join-Path $testRoot 'native runtimes before move'
    [void][IO.Directory]::CreateDirectory((Join-Path $nativeRoot 'cache'))
    $nativeManifest = [pscustomobject]@{ bootstrap = [pscustomobject]@{} }
    foreach ($id in @('git', 'ffmpeg')) {
        $spec = Get-QPetSuiteProperty $manifest.bootstrap $id | ConvertTo-Json -Depth 15 | ConvertFrom-Json
        $spec.artifact.url = 'https://github.com/qpet-fixture/' + $spec.artifact.filename
        $nativeManifest.bootstrap | Add-Member -NotePropertyName $id -NotePropertyValue $spec
        $source = Join-Path $testRoot ('native archive source-' + $id)
        $archiveRoot = Get-QPetSuiteProperty $spec 'archiveRoot' ''
        $package = if ($archiveRoot) { Join-Path $source $archiveRoot } else { $source }
        foreach ($relative in @($spec.requiredFiles) + @('dependencies/extra-library.dll', 'licenses/extra-notice.txt')) {
            $file = Join-Path $package $relative
            [void][IO.Directory]::CreateDirectory((Split-Path -Parent $file))
            [IO.File]::WriteAllText($file, ('native fixture: ' + $relative))
        }
        $archive = Join-Path $nativeRoot ('cache/' + $spec.artifact.filename)
        [IO.Compression.ZipFile]::CreateFromDirectory($source, $archive)
        $spec.artifact.sha256 = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
    }
    $gitEntry = Install-QPetSuiteGit $nativeRoot $nativeManifest
    $media = Install-QPetSuiteFfmpeg $nativeRoot $nativeManifest
    foreach ($id in @('git', 'ffmpeg')) {
        $spec = Get-QPetSuiteProperty $nativeManifest.bootstrap $id
        $target = Join-Path $nativeRoot ('runtime/' + $id + '/' + $spec.version)
        Assert-That (Test-Path -LiteralPath (Join-Path $target 'dependencies/extra-library.dll')) 'Runtime dependencies must stay with their executable.'
        Assert-That (Test-Path -LiteralPath (Join-Path $target 'licenses/extra-notice.txt')) 'Upstream notices must not be discarded.'
    }
    Assert-That ((Install-QPetSuiteGit $nativeRoot $nativeManifest) -ceq $gitEntry) 'A matching installed runtime must be reusable without network.'
    $nativeMoved = Join-Path $testRoot 'native runtimes after move'
    [IO.Directory]::Move($nativeRoot, $nativeMoved)
    $movedGit = Install-QPetSuiteGit $nativeMoved $nativeManifest
    $movedMedia = Install-QPetSuiteFfmpeg $nativeMoved $nativeManifest
    Assert-That ($movedGit.StartsWith($nativeMoved) -and $movedMedia.ffmpeg.StartsWith($nativeMoved) -and $movedMedia.ffprobe.StartsWith($nativeMoved)) 'Runtime paths must be recalculated from the current root after a physical move.'
    Assert-That (!(Test-Path -LiteralPath $nativeRoot)) 'A native runtime must remain usable without the original folder.'
    Write-QPetSuiteJson (Join-Path $nativeMoved 'state/install.json') @{ schemaVersion = 1; root = $nativeMoved
        paths = @{ git = $movedGit; ffmpeg = $movedMedia.ffmpeg; ffprobe = $movedMedia.ffprobe }
        runtimeVersions = @{ git = 'fixture-git'; ffmpeg = 'fixture-ffmpeg'; ffprobe = 'fixture-ffprobe' } }
    $nativeStatus = Get-QPetSuiteStatus $nativeMoved
    Assert-That (@($nativeStatus.runtimes | Where-Object { $_.installed -and $_.health -ceq 'installed' }).Count -eq 3) 'Status must identify the three installed native tools.'
    [IO.File]::WriteAllText($movedMedia.ffprobe, 'unexpected replacement')
    Assert-Throws { Install-QPetSuiteFfmpeg $nativeMoved $nativeManifest } 'A changed required executable cannot be reported as a verified cache hit.'
    $badRuntime = $nativeManifest.bootstrap.git | ConvertTo-Json -Depth 15 | ConvertFrom-Json
    $badRuntime.version = '../outside'
    Assert-Throws { Install-QPetSuiteArchiveRuntime $nativeMoved 'git' $badRuntime } 'A runtime version must not escape its private directory.'
    $badRuntime.version = '1.0.0'
    $badRuntime.requiredFiles += '../outside.txt'
    Assert-Throws { Install-QPetSuiteArchiveRuntime $nativeMoved 'git' $badRuntime } 'Runtime package paths must reject traversal before extracting.'

    # ZIP extraction must reject traversal on both POSIX and Windows path spellings.
    foreach ($name in @('../outside.txt', 'folder/../../outside.txt', 'C:/outside.txt')) {
        $archive = Join-Path $testRoot ([guid]::NewGuid().ToString('N') + '.zip')
        $zip = [IO.Compression.ZipFile]::Open($archive, [IO.Compression.ZipArchiveMode]::Create)
        try {
            $entry = $zip.CreateEntry($name)
            $writer = [IO.StreamWriter]::new($entry.Open())
            try { $writer.Write('must not escape') } finally { $writer.Dispose() }
        } finally { $zip.Dispose() }
        $target = Join-Path $testRoot ('extract-' + [guid]::NewGuid().ToString('N'))
        Assert-Throws { Expand-QPetSuiteZip $archive $target } 'Unsafe ZIP entries must be rejected.'
    }
    Assert-That (!(Test-Path -LiteralPath (Join-Path $testRoot 'outside.txt'))) 'No archive member may escape.'

    $statusRoot = Join-Path $testRoot 'readonly-status'
    $status = Get-QPetSuiteStatus $statusRoot
    Assert-That (!$status.installed -and @($status.components).Count -eq 3) 'Fresh-machine status must report three missing components.'
    Assert-That (!(Test-Path -LiteralPath $statusRoot)) 'Status must remain read-only.'

    # A physical folder move leaves absolute paths in uv launchers and cached
    # build records. Repair generated environments without touching instance data
    # or ever launching programs from the former location.
    $beforeMove = Join-Path $testRoot 'original suite'
    $afterMove = Join-Path $testRoot 'moved suite with spaces'
    $privateFiles = @('config/suite.json', 'instances/astrbot/data/data_v4.db',
        'instances/maibot/data/history.db', 'instances/maibot/plugins/custom/settings.toml')
    $generatedFiles = @('runtime/uv-tools/astrbot/pyvenv.cfg', 'runtime/uv-tools/maibot/pyvenv.cfg',
        'runtime/bin/astrbot.exe', 'runtime/bin/maibot.exe', 'state/installed-astrbot.json', 'state/installed-maibot.json')
    foreach ($relative in $privateFiles + $generatedFiles) {
        $fixture = Join-Path $beforeMove $relative
        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $fixture))
        [IO.File]::WriteAllText($fixture, 'preserve or regenerate fixture')
    }
    $linkType = if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) { 'Junction' } else { 'SymbolicLink' }
    foreach ($minor in @('3.12', '3.13')) {
        $pythonDistribution = Join-Path $beforeMove ('runtime/python/cpython-' + $minor + '.11-windows-x86_64-none')
        [void][IO.Directory]::CreateDirectory($pythonDistribution)
        [IO.File]::WriteAllText((Join-Path $pythonDistribution 'python.exe'), 'preserve copied private interpreter')
        New-Item -ItemType $linkType -Path (Join-Path $beforeMove ('runtime/python/cpython-' + $minor + '-windows-x86_64-none')) -Target $pythonDistribution | Out-Null
    }
    $hardLinkTarget = Join-Path $testRoot 'hardlink target.txt'
    [IO.File]::WriteAllText($hardLinkTarget, 'retain hardlinked file outside generated environment')
    New-Item -ItemType HardLink -Path (Join-Path $beforeMove 'runtime/uv-tools/astrbot/shared-file.txt') -Target $hardLinkTarget | Out-Null
    Write-QPetSuiteJson (Join-Path $beforeMove 'state/install.json') @{
        schemaVersion = 1; root = $beforeMove; paths = @{ astrbot = (Join-Path $beforeMove 'runtime/bin/astrbot.exe') }
    }
    $buildRootBefore = Join-Path $beforeMove 'build/vendor-fixture'
    $productFiles = @('llbot/llbot.js',
        ('wheels/astrbot-' + $manifest.components.astrbot.version + '-py3-none-any.whl'),
        ('wheels/maibot-' + $manifest.components.maibot.version + '-py3-none-any.whl'),
        'wheels/maibot_dashboard-1.10.8-py3-none-any.whl', 'maibot-onebot/_manifest.json')
    foreach ($relative in $productFiles) {
        $fixture = Join-Path $buildRootBefore ('artifacts/' + $relative)
        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $fixture))
        [IO.File]::WriteAllText($fixture, 'copied build product')
    }
    Write-QPetSuiteJson (Join-Path $buildRootBefore 'build.json') @{
        artifactDirectory = (Join-Path $buildRootBefore 'artifacts'); checksums = (Join-Path $buildRootBefore 'artifacts.sha256.json')
        artifacts = @{ astrbotWheel = (Join-Path $buildRootBefore ('artifacts/' + $productFiles[1])) }
    }
    [IO.Directory]::Move($beforeMove, $afterMove)
    $oldInstall = Read-QPetSuiteJson (Join-Path $afterMove 'state/install.json')
    $relocation = Get-QPetSuiteRelocation $afterMove $oldInstall
    Assert-That ([bool]$relocation -and !(Test-Path -LiteralPath $beforeMove)) 'A moved suite must be identified even after its former root disappears.'
    Assert-Throws { Set-QPetSuiteEnvironment $afterMove $oldInstall } 'Startup must reject old executable and Q-PET home paths before applying the environment.'
    Assert-That (Get-QPetSuiteStatus $afterMove).relocationRequired 'Read-only status must report the required relocation repair.'
    Assert-Throws { Assert-QPetSuiteGeneratedPath $afterMove '../outside' } 'Generated runtime replacement cannot escape the chosen root.'
    Reset-QPetSuiteRelocatedPython $afterMove $relocation
    foreach ($minor in @('3.12', '3.13')) {
        $alias = Get-Item -LiteralPath (Join-Path $afterMove ('runtime/python/cpython-' + $minor + '-windows-x86_64-none')) -Force -ErrorAction SilentlyContinue
        Assert-That (!$alias) 'A moved uv minor alias must be unlinked without following its absent old target.'
        $interpreter = Join-Path $afterMove ('runtime/python/cpython-' + $minor + '.11-windows-x86_64-none/python.exe')
        Assert-That ([IO.File]::ReadAllText($interpreter) -ceq 'preserve copied private interpreter') 'Unlinking an alias must retain the copied real Python distribution.'
    }
    Assert-That ([IO.File]::ReadAllText($hardLinkTarget) -ceq 'retain hardlinked file outside generated environment') 'Removing a generated hardlink must retain its other directory entry.'
    foreach ($relative in $privateFiles) {
        Assert-That ([IO.File]::ReadAllText((Join-Path $afterMove $relative)) -ceq 'preserve or regenerate fixture') 'Relocation must retain credentials, database bytes and custom plugin settings.'
    }
    foreach ($relative in $generatedFiles) {
        Assert-That (!(Test-Path -LiteralPath (Join-Path $afterMove $relative))) 'Relocation must remove stale generated uv environments and launchers.'
    }
    $currentInstall = [pscustomobject]@{ schemaVersion = 1; root = $afterMove }
    Write-QPetSuiteJson (Join-Path $afterMove 'state/install.json') $currentInstall
    Assert-Throws { Assert-QPetSuiteInstallationLocation $afterMove $currentInstall } 'An interrupted repair must remain blocked even after installation paths were rewritten.'
    Complete-QPetSuiteRelocation $afterMove $relocation -ShortcutPath (Join-Path $testRoot 'nonexistent-test-startup.lnk')
    Assert-QPetSuiteInstallationLocation $afterMove $currentInstall
    Assert-That (!(Test-Path -LiteralPath (Join-Path $testRoot 'nonexistent-test-startup.lnk'))) 'Repair must not create a login startup item.'
    $buildRootAfter = Join-Path $afterMove 'build/vendor-fixture'
    $cachedBuild = Read-QPetSuiteJson (Join-Path $buildRootAfter 'build.json')
    $rebound = Resolve-QPetSuiteCachedBuild $buildRootAfter $cachedBuild $manifest '1.10.8'
    Assert-That ($rebound.artifactDirectory -eq (Join-Path $buildRootAfter 'artifacts') -and
        $rebound.checksums -eq (Join-Path $buildRootAfter 'artifacts.sha256.json')) 'Build provenance paths must use the current verified directory.'
    foreach ($property in $rebound.artifacts.PSObject.Properties) {
        Assert-That ($property.Value.StartsWith($buildRootAfter) -and (Test-Path -LiteralPath $property.Value)) 'Every cached wheel/core/adapter path must be rebound without using the removed original folder.'
    }
    Assert-Throws { Resolve-QPetSuiteCachedBuild $buildRootAfter $cachedBuild $manifest '../escape' } 'Wheel paths may not be derived from traversal-like versions.'

    # Copying (rather than moving) retains an alias pointing at a live old root.
    # Only the copied alias may be removed; no target is traversed or modified.
    $copyOriginal = Join-Path $testRoot 'python alias original'
    $copyRoot = Join-Path $testRoot 'python alias copy'
    $patchRelative = 'runtime/python/cpython-3.13.11-windows-x86_64-none'
    $aliasRelative = 'runtime/python/cpython-3.13-windows-x86_64-none'
    foreach ($directory in @($copyOriginal, $copyRoot)) {
        $distribution = Join-Path $directory $patchRelative
        [void][IO.Directory]::CreateDirectory($distribution)
        [IO.File]::WriteAllText((Join-Path $distribution 'python.exe'), 'retain actual patch directory')
        New-Item -ItemType $linkType -Path (Join-Path $directory $aliasRelative) -Target (Join-Path $copyOriginal $patchRelative) | Out-Null
    }
    $copyRelocation = [pscustomobject]@{ schemaVersion = 1; previousRoot = $copyOriginal }
    $nestedLink = Join-Path $copyRoot ($patchRelative + '/external-directory')
    New-Item -ItemType $linkType -Path $nestedLink -Target (Join-Path $copyOriginal $patchRelative) | Out-Null
    try {
        $failure = ''
        try { Reset-QPetSuiteRelocatedPython $copyRoot $copyRelocation } catch { $failure = $_.Exception.Message }
        Assert-That ($failure.Contains($patchRelative + '/external-directory') -and !$failure.Contains($testRoot)) 'Rejected nested links must name only their generated relative path.'
        Assert-That ([bool](Get-Item -LiteralPath (Join-Path $copyRoot $aliasRelative) -Force)) 'All paths must be validated before unlinking an allowed alias.'
        Assert-That (!(Test-Path -LiteralPath (Join-Path $copyRoot 'state/relocation-pending.json'))) 'A rejected nested link must not start a partial repair.'
    } finally { [IO.Directory]::Delete($nestedLink, $false) }
    try {
        Reset-QPetSuiteRelocatedPython $copyRoot $copyRelocation
        Assert-That (!(Get-Item -LiteralPath (Join-Path $copyRoot $aliasRelative) -Force -ErrorAction SilentlyContinue)) 'The copied alias must be removed.'
        Assert-That ([bool](Get-Item -LiteralPath (Join-Path $copyOriginal $aliasRelative) -Force)) 'The original installation alias must be retained.'
        foreach ($directory in @($copyOriginal, $copyRoot)) {
            Assert-That ([IO.File]::ReadAllText((Join-Path $directory ($patchRelative + '/python.exe'))) -ceq 'retain actual patch directory') 'Neither actual Python distribution may be deleted through its alias.'
        }
        # A retry can encounter aliases uv already recreated at the new root.
        New-Item -ItemType $linkType -Path (Join-Path $copyRoot $aliasRelative) -Target (Join-Path $copyRoot $patchRelative) | Out-Null
        Reset-QPetSuiteRelocatedPython $copyRoot $copyRelocation
        Assert-That (!(Get-Item -LiteralPath (Join-Path $copyRoot $aliasRelative) -Force -ErrorAction SilentlyContinue)) 'A pending repair may safely unlink a newly recreated internal alias.'
        # A correctly named alias is insufficient: an external target remains forbidden.
        $externalDistribution = Join-Path $testRoot 'external/cpython-3.13.11-windows-x86_64-none'
        [void][IO.Directory]::CreateDirectory($externalDistribution)
        [IO.File]::WriteAllText((Join-Path $externalDistribution 'python.exe'), 'external interpreter')
        New-Item -ItemType $linkType -Path (Join-Path $copyRoot $aliasRelative) -Target $externalDistribution | Out-Null
        try {
            Assert-Throws { Reset-QPetSuiteRelocatedPython $copyRoot $copyRelocation } 'Even a uv-shaped alias must reject a target outside current and previous private Python roots.'
            Assert-That ([IO.File]::ReadAllText((Join-Path $externalDistribution 'python.exe')) -ceq 'external interpreter') 'An external alias target must remain untouched.'
        } finally { [IO.Directory]::Delete((Join-Path $copyRoot $aliasRelative), $false) }
    } finally { [IO.Directory]::Delete((Join-Path $copyOriginal $aliasRelative), $false) }

    $linkedRoot = Join-Path $testRoot 'linked generated environment'
    $outside = Join-Path $testRoot 'external retained data'
    [void][IO.Directory]::CreateDirectory((Join-Path $linkedRoot 'runtime/uv-tools'))
    [void][IO.Directory]::CreateDirectory($outside)
    [IO.File]::WriteAllText((Join-Path $outside 'keep.txt'), 'external state')
    $linkType = if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) { 'Junction' } else { 'SymbolicLink' }
    $linkedEnvironment = Join-Path $linkedRoot 'runtime/uv-tools/astrbot'
    New-Item -ItemType $linkType -Path $linkedEnvironment -Target $outside | Out-Null
    try {
        Assert-Throws { Reset-QPetSuiteRelocatedPython $linkedRoot $relocation } 'A linked generated environment must block repair before any deletion.'
        Assert-That ([IO.File]::ReadAllText((Join-Path $outside 'keep.txt')) -ceq 'external state') 'The external target must stay untouched.'
        Assert-That (!(Test-Path -LiteralPath (Join-Path $linkedRoot 'state/relocation-pending.json'))) 'Unsafe path validation must finish before changing relocation state.'
    } finally { [IO.Directory]::Delete($linkedEnvironment) }

    # An interrupted install must not launch upstream defaults, even if its
    # executable/install metadata was already written by an older controller.
    $incomplete = Join-Path $testRoot 'incomplete initialization'
    Write-QPetSuiteJson (Join-Path $incomplete 'state\install.json') @{ schemaVersion = 1 }
    foreach ($stage in @('missing', 'private-only', 'wrong-schema')) {
        if ($stage -ne 'missing') { Write-QPetSuiteJson (Join-Path $incomplete 'config\suite.json') @{ schemaVersion = 1 } }
        if ($stage -eq 'wrong-schema') { Write-QPetSuiteJson (Join-Path $incomplete 'state\configuration.json') @{ schemaVersion = 2 } }
        $failure = ''
        try { Start-QPetSuiteManaged $incomplete 'astrbot' } catch { $failure = $_.Exception.Message }
        Assert-That ($failure -like '*configuration is incomplete*') 'Starting an uninitialized suite must fail at the safe configuration gate.'
        Assert-That (!(Test-Path -LiteralPath (Join-Path $incomplete 'state\processes.json'))) 'A blocked start must not write a process record.'
    }
    Write-QPetSuiteJson (Join-Path $incomplete 'state\configuration.json') @{ schemaVersion = 1; configured = $false }
    Assert-QPetSuiteInitialized $incomplete

    $portsRoot = Join-Path $testRoot 'ports'
    Write-QPetSuiteJson (Join-Path $portsRoot 'state\configuration.json') @{ ports = @{ onebot = 6185; astrbotWeb = 6185 } }
    Assert-Throws { Get-QPetSuitePorts $portsRoot } 'Overlapping ports must be rejected.'
    Write-QPetSuiteJson (Join-Path $portsRoot 'state\configuration.json') @{ ports = @{ onebot = 80 } }
    Assert-Throws { Get-QPetSuitePorts $portsRoot } 'Privileged ports must be rejected.'
    Write-QPetSuiteJson (Join-Path $portsRoot 'state\configuration.json') @{ ports = @{ maiBridge = 6700 } }
    Assert-Throws { Get-QPetSuitePorts $portsRoot } 'The MaiBot bridge must not overlap a component port.'
    Write-QPetSuiteJson (Join-Path $portsRoot 'state\configuration.json') @{ ports = @{ qpetBridge = 17671 } }
    Assert-Throws { Get-QPetSuitePorts $portsRoot } 'The Q-PET bridge must not overlap the MaiBot bridge.'
    Write-QPetSuiteJson (Join-Path $portsRoot 'state\configuration.json') @{ ports = @{ qpetBridge = 18670; maiBridge = 18671 } }
    $ports = Get-QPetSuitePorts $portsRoot
    Assert-That ($ports.qpetBridge -eq 18670 -and $ports.maiBridge -eq 18671) 'Bridge port overrides must be read from the generated configuration.'
    $vendorMaiPorts = @(Get-QPetSuiteReservedPorts 'maibot' $ports ([pscustomobject]@{ sourceMode = 'Vendor' }))
    Assert-That ($vendorMaiPorts.Count -eq 2 -and $ports.maibotWeb -in $vendorMaiPorts -and $ports.maiBridge -in $vendorMaiPorts) 'Vendor MaiBot must reserve its dashboard and bridge listeners.'
    Assert-That ($ports.qpetBridge -notin $vendorMaiPorts) 'MaiBot must not reserve the Q-PET panel bridge listener.'
    $releaseMaiPorts = @(Get-QPetSuiteReservedPorts 'maibot' $ports ([pscustomobject]@{ sourceMode = 'Release' }))
    Assert-That ($releaseMaiPorts.Count -eq 1 -and $releaseMaiPorts[0] -eq $ports.maibotWeb) 'Release MaiBot must not reserve a bridge that is not installed.'

    # Exercise atomic state replacement and exclusive lifecycle locks.
    $jsonPath = Join-Path $testRoot 'state\replacement.json'
    Write-QPetSuiteJson $jsonPath @{ value = 'first' }
    Write-QPetSuiteJson $jsonPath @{ value = 'second' }
    Assert-That ((Read-QPetSuiteJson $jsonPath).value -eq 'second') 'State replacement must be atomic and readable.'
    $lock = Enter-QPetSuiteLock $testRoot
    try { Assert-Throws { $other = Enter-QPetSuiteLock $testRoot; $other.Dispose() } 'Concurrent lifecycle operations must not acquire the same lock.' }
    finally { $lock.Dispose() }

    if ($WindowsLifecycle) {
        Assert-QPetSuiteWindows
        # Repair only the exact previous startup link, in a disposable folder;
        # tests never write the user's actual Windows startup folder.
        $startupFixture = Join-Path $testRoot 'relocated-startup.lnk'
        $newController = Join-Path $afterMove 'control/tools/Start-QPetSuite.ps1'
        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $newController))
        [IO.File]::WriteAllText($newController, '# fixture')
        $comShell = New-Object -ComObject WScript.Shell
        try {
            $link = $comShell.CreateShortcut($startupFixture)
            try {
                $link.TargetPath = Get-QPetSuitePowerShell
                $oldController = Join-Path $beforeMove 'control/tools/Start-QPetSuite.ps1'
                $link.Arguments = (@('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $oldController, '-Root', $beforeMove) |
                    ForEach-Object { ConvertTo-QPetSuiteArgument $_ }) -join ' '
                $link.WorkingDirectory = $beforeMove
                $link.Save()
            } finally { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($link) }
            Complete-QPetSuiteRelocation $afterMove $relocation -ShortcutPath $startupFixture
            $link = $comShell.CreateShortcut($startupFixture)
            try {
                Assert-That ($link.WorkingDirectory -ieq $afterMove -and $link.Arguments.Contains($newController)) 'An orphaned owned startup link must follow the repaired location.'
                $link.Arguments = '-NoProfile -Command "unrelated fixture"'
                $link.Save()
            } finally { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($link) }
            Complete-QPetSuiteRelocation $afterMove $relocation -ShortcutPath $startupFixture
            $link = $comShell.CreateShortcut($startupFixture)
            try { Assert-That ($link.Arguments -ceq '-NoProfile -Command "unrelated fixture"') 'Unrelated startup entries must never be rewritten.' }
            finally { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($link) }
            [void][IO.Directory]::CreateDirectory($beforeMove)
            $link = $comShell.CreateShortcut($startupFixture)
            try {
                $oldArguments = (@('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $oldController, '-Root', $beforeMove) |
                    ForEach-Object { ConvertTo-QPetSuiteArgument $_ }) -join ' '
                $link.Arguments = $oldArguments
                $link.WorkingDirectory = $beforeMove
                $link.Save()
            } finally { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($link) }
            Complete-QPetSuiteRelocation $afterMove $relocation -ShortcutPath $startupFixture
            $link = $comShell.CreateShortcut($startupFixture)
            try { Assert-That ($link.Arguments -ceq $oldArguments -and $link.WorkingDirectory -ieq $beforeMove) 'Copying a folder must not take over the still-existing original installation startup.' }
            finally { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($link) }
        } finally { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($comShell) }
        $aclRoot = Join-Path $testRoot 'private runtime'
        Initialize-QPetSuiteRoot $aclRoot
        $acl = Get-Acl -LiteralPath $aclRoot
        Assert-That $acl.AreAccessRulesProtected 'The private runtime must not inherit access from a shared parent.'
        $allowed = @([Security.Principal.WindowsIdentity]::GetCurrent().User.Value, 'S-1-5-18', 'S-1-5-32-544')
        foreach ($rule in $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
            Assert-That ($rule.IdentityReference.Value -in $allowed) 'Only the current user, SYSTEM and administrators may access suite credentials.'
        }
        Initialize-QPetSuiteRoot $aclRoot
        $unrelated = Join-Path $testRoot 'unrelated'
        [void][IO.Directory]::CreateDirectory($unrelated)
        [IO.File]::WriteAllText((Join-Path $unrelated 'keep.txt'), 'unrelated data')
        Assert-Throws { Initialize-QPetSuiteRoot $unrelated } 'The installer must not take over a nonempty unrelated directory.'
        $lifecycle = Join-Path $testRoot 'lifecycle with spaces'
        $wrapper = Join-Path $lifecycle 'control\tools\suite\Run-Component.ps1'
        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $wrapper))
        Copy-Item -LiteralPath (Join-Path $repo 'tools\suite\QPetSuite.psm1') -Destination (Join-Path (Split-Path -Parent $wrapper) 'QPetSuite.psm1')
        Copy-Item -LiteralPath (Join-Path $repo 'tools\suite\QPetPythonIdentity.ps1') -Destination (Join-Path (Split-Path -Parent $wrapper) 'QPetPythonIdentity.ps1')
        @'
param([string]$Root, [string]$Component, [string]$InstanceId)
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'QPetSuite.psm1') -DisableNameChecking
$job = New-QPetSuiteLifetimeJob
try {
    $child = Start-Process -FilePath (Get-QPetSuitePowerShell) -ArgumentList '-NoProfile -Command "Start-Sleep -Seconds 90"' -PassThru -WindowStyle Hidden
    [IO.File]::WriteAllText((Join-Path $Root 'child.pid'), [string]$child.Id)
    Start-Sleep -Seconds 90
} finally { $job.Dispose() }
'@ | Set-Content -LiteralPath $wrapper -Encoding ASCII
        $powerShell = Get-QPetSuitePowerShell
        Write-QPetSuiteJson (Join-Path $lifecycle 'state\install.json') @{ schemaVersion = 1; sourceMode = 'Vendor'; paths = @{ llbot = $powerShell; astrbot = $powerShell; maibot = $powerShell } }
        $listeners = @()
        $freePorts = @()
        try {
            1..7 | ForEach-Object {
                $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
                $listener.Start(); $listeners += $listener; $freePorts += $listener.LocalEndpoint.Port
            }
        } finally { $listeners | ForEach-Object { $_.Stop() } }
        Write-QPetSuiteJson (Join-Path $lifecycle 'config\suite.json') @{ schemaVersion = 1 }
        Write-QPetSuiteJson (Join-Path $lifecycle 'state\configuration.json') @{ schemaVersion = 1; configured = $false; ports = @{ llbotWeb = $freePorts[0]; onebot = $freePorts[1]; astrbotWeb = $freePorts[2]; astrbotWs = $freePorts[3]; maibotWeb = $freePorts[4]; qpetBridge = $freePorts[5]; maiBridge = $freePorts[6] } }
        $collision = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $freePorts[2])
        $collision.Start()
        try { Assert-Throws { Start-QPetSuiteManaged $lifecycle 'astrbot' } 'An unrelated port listener must block startup without being killed.' }
        finally { $collision.Stop() }
        $bridgeCollision = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $freePorts[6])
        $bridgeCollision.Start()
        try {
            Assert-Throws { Start-QPetSuiteManaged $lifecycle 'maibot' } 'An unrelated bridge listener must block Vendor MaiBot startup.'
            Assert-That (Test-QPetSuitePort $freePorts[6]) 'Blocking MaiBot startup must leave the unrelated bridge listener running.'
        } finally { $bridgeCollision.Stop() }
        Start-QPetSuiteManaged $lifecycle 'astrbot'
        try {
            $first = (Get-QPetSuiteProcessRecords $lifecycle)['astrbot']
            Assert-That (Test-QPetSuiteOwnedProcess $lifecycle $first) 'A new managed wrapper must prove its identity.'
            Start-QPetSuiteManaged $lifecycle 'astrbot'
            $second = (Get-QPetSuiteProcessRecords $lifecycle)['astrbot']
            Assert-That ($first.pid -eq $second.pid) 'Starting twice must not spawn a duplicate.'
            $deadline = [DateTime]::UtcNow.AddSeconds(10)
            $childStamp = Join-Path $lifecycle 'child.pid'
            while (!(Test-Path -LiteralPath $childStamp) -and [DateTime]::UtcNow -lt $deadline) { Start-Sleep -Milliseconds 100 }
            Assert-That (Test-Path -LiteralPath $childStamp) 'The wrapper must create its job-protected child.'
            $childPid = [int][IO.File]::ReadAllText($childStamp)
            Assert-That ([bool](Get-Process -Id $childPid -ErrorAction SilentlyContinue)) 'The child must be running before Stop.'
            $first.startTimeUtcTicks = '1'
            Assert-That (!(Test-QPetSuiteOwnedProcess $lifecycle $first)) 'A reused PID/start-time mismatch must never count as owned.'
        } finally { Stop-QPetSuiteManaged $lifecycle 'astrbot' }
        $deadline = [DateTime]::UtcNow.AddSeconds(5)
        while ((Get-Process -Id $childPid -ErrorAction SilentlyContinue) -and [DateTime]::UtcNow -lt $deadline) { Start-Sleep -Milliseconds 100 }
        Assert-That (!(Get-Process -Id $childPid -ErrorAction SilentlyContinue)) 'Stopping the wrapper must also stop its job-protected descendant.'
        $status = Get-QPetSuiteStatus $lifecycle
        Assert-That (!($status.components | Where-Object id -eq 'astrbot').running) 'Stop must terminate the managed wrapper.'
    }
    & (Join-Path $PSScriptRoot 'local-update-runtime.tests.ps1')
    & (Join-Path $PSScriptRoot 'relocation-boundary.tests.ps1')
    Write-Host 'Q-PET suite installer boundary tests passed.'
} finally {
    if (Test-Path -LiteralPath $testRoot) { Remove-Item -LiteralPath $testRoot -Recurse -Force }
}
