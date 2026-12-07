[CmdletBinding()]
param([Parameter(Mandatory = $true)][string]$Repository)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

# This test moves the entire checked-out tree, including installed programs.
# Run only on the disposable Windows CI worker, never on a user's installation.
if ($env:GITHUB_ACTIONS -cne 'true' -or [Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
    throw 'The complete relocation test requires a disposable Windows GitHub Actions workspace.'
}
$original = [IO.Path]::GetFullPath($Repository).TrimEnd('\', '/')
if ($original -ine [IO.Path]::GetFullPath($env:GITHUB_WORKSPACE).TrimEnd('\', '/')) {
    throw 'The relocation test must target the current GitHub Actions checkout.'
}
$parent = Split-Path -Parent $original
$moved = Join-Path $parent ('Q-PET moved folder ' + [guid]::NewGuid().ToString('N'))
$beforeRoot = Join-Path $original '.runtime/suite'
$beforeState = Get-Content -LiteralPath (Join-Path $beforeRoot 'state/install.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($beforeState.sourceMode -cne 'Vendor' -or !$beforeState.sourceBuild.buildId) {
    throw 'A complete source installation must precede relocation testing.'
}

function Assert-Relocation([bool]$Condition, [string]$Message) {
    if (!$Condition) { throw ('Relocation regression: ' + $Message) }
}

function Move-QPetRelocationDirectory {
    param([Parameter(Mandatory = $true)][string]$Source,
          [Parameter(Mandatory = $true)][string]$Destination)
    $comparison = if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) {
        [StringComparison]::OrdinalIgnoreCase
    } else { [StringComparison]::Ordinal }
    $paths = @()
    foreach ($value in @($Source, $Destination)) {
        if ([string]::IsNullOrWhiteSpace($value) -or $value -match '[\x00\r\n]' -or ![IO.Path]::IsPathRooted($value)) {
            throw 'Relocation requires absolute directory paths.'
        }
        $full = [IO.Path]::GetFullPath($value)
        $root = [IO.Path]::GetPathRoot($full)
        # Windows PowerShell's framework lacks IsPathFullyQualified. Requiring
        # the resolved root prefix also rejects drive-relative and rooted-only paths.
        if (!$value.Replace([IO.Path]::AltDirectorySeparatorChar, [IO.Path]::DirectorySeparatorChar).StartsWith($root, $comparison)) {
            throw 'Relocation requires fully qualified directory paths.'
        }
        $paths += $full.TrimEnd('\', '/')
    }
    $sourcePath, $targetPath = $paths
    $parent = [IO.Path]::GetDirectoryName($sourcePath)
    if (!$parent -or ![string]::Equals($parent, [IO.Path]::GetDirectoryName($targetPath), $comparison) -or
        !(Test-Path -LiteralPath $sourcePath -PathType Container) -or
        (Get-Item -LiteralPath $targetPath -Force -ErrorAction SilentlyContinue)) {
        throw 'Relocation requires a real source directory and an absent sibling destination.'
    }
    $cursor = $sourcePath
    while ($cursor) {
        $entry = Get-Item -LiteralPath $cursor -Force -ErrorAction Stop
        if (($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw 'Relocation paths must not contain links or junctions.'
        }
        $next = [IO.Path]::GetDirectoryName($cursor)
        if ($next -eq $cursor) { break }
        $cursor = $next
    }
    # This is one same-parent rename. A sharing violation remains fatal;
    # never copy children, change their attributes or merge a destination.
    [IO.Directory]::Move($sourcePath, $targetPath)
}

function Private-Identity($Configuration) {
    # Compare in memory; never print credentials or fixture account fields.
    return [ordered]@{
        model = $Configuration.model
        qq = $Configuration.qq
        onebot = $Configuration.onebotToken
        cooperation = $Configuration.cooperation
        ports = $Configuration.ports
    } | ConvertTo-Json -Depth 20 -Compress
}

# Nonempty fixture values make this a real preservation check. All routes stay
# disabled; applying these values makes no model request and does not log in QQ.
$fixture = @{
    qq = @{ enabled = $false; botQQ = '12345001'; ownerQQ = '12345002'; qpetGroups = @('60000101') }
    model = @{ enabled = $false; id = 'cn/relocation-fixture'; apiKey = 'fixture-relocation-model-key'; maxTokens = 6144 }
    cooperation = @{ enabled = $false; dialogueAgent = 'astrbot'; toolAgent = 'astrbot'; groups = @('60000102') }
} | ConvertTo-Json -Depth 10 -Compress
$fixture | & $beforeState.paths.python (Join-Path $original 'tools/suite/configure.py') --root $beforeRoot apply --stdin | Out-Null
Assert-Relocation ($LASTEXITCODE -eq 0) 'fixture configuration could not be applied'
$beforeConfig = Get-Content -LiteralPath (Join-Path $beforeRoot 'config/suite.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$beforeIdentity = Private-Identity $beforeConfig
$sentinels = @('.runtime/qpet/relocation-user-state.txt',
    '.runtime/suite/instances/llbot/relocation-user-state.txt',
    '.runtime/suite/instances/astrbot/relocation-user-state.txt',
    '.runtime/suite/instances/maibot/relocation-user-state.txt')
foreach ($relative in $sentinels) {
    [IO.File]::WriteAllText((Join-Path $original $relative), 'Retain this instance-owned CI fixture.')
}

$didMove = $false
$processDirectory = [Environment]::CurrentDirectory
try {
    # Release compiler-server working directories from the source installation.
    & $beforeState.paths.dotnet build-server shutdown
    Assert-Relocation ($LASTEXITCODE -eq 0) 'managed build servers could not stop before moving the project'
    Set-Location -LiteralPath $parent
    # Set-Location only changes the PowerShell provider location. Windows also
    # holds the native process current directory open against rename/move.
    [Environment]::CurrentDirectory = $parent
    Move-QPetRelocationDirectory -Source $original -Destination $moved
    $didMove = $true
    Set-Location -LiteralPath $moved
    Assert-Relocation (!(Test-Path -LiteralPath $original)) 'the old path must be absent throughout the test'

    $root = Join-Path $moved '.runtime/suite'
    $relocatedQPetHome = Join-Path $moved '.runtime/qpet'
    # A moved environment must be repaired before any stale executable launches.
    $ErrorActionPreference = 'Continue' # Windows PowerShell wraps expected native stderr in ErrorRecords.
    try {
        $startOutput = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $moved 'tools/Start-QPetSuite.ps1') -Root $root -Json 2>&1
        $startExit = $LASTEXITCODE
    } finally { $ErrorActionPreference = 'Stop' }
    Assert-Relocation ($startExit -ne 0) 'a moved installation started before repair'
    Assert-Relocation (($startOutput | Out-String) -match '(?i)relocat|moved|different directory|reinstall') 'the moved-start error must explain how to repair it'

    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $moved 'tools/Install-QPetSuite.ps1') -Root $root -QPetHome $relocatedQPetHome -SourceMode Vendor -NoStart
    Assert-Relocation ($LASTEXITCODE -eq 0) 'reinstalling at the new path failed'
    $after = Get-Content -LiteralPath (Join-Path $root 'state/install.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $afterConfig = Get-Content -LiteralPath (Join-Path $root 'config/suite.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    Assert-Relocation ($after.root -ieq $root -and $after.qpetHome -ieq $relocatedQPetHome -and $after.repository -ieq $moved) 'installation ownership still points at the old directory'
    Assert-Relocation ($after.sourceBuild.buildId -ceq $beforeState.sourceBuild.buildId -and $after.sourceBuild.createdAt -ceq $beforeState.sourceBuild.createdAt) 'moving unchanged source must reuse the verified build'
    Assert-Relocation (!(Test-Path -LiteralPath $original)) 'repair recreated or depended on the old checkout path'
    Assert-Relocation ((Private-Identity $afterConfig) -ceq $beforeIdentity) 'reinstallation changed private model/QQ/bridge configuration'
    foreach ($relative in $sentinels) {
        Assert-Relocation ([IO.File]::ReadAllText((Join-Path $moved $relative)) -ceq 'Retain this instance-owned CI fixture.') 'instance-owned data was lost'
    }
    foreach ($name in @('python', 'uv', 'node', 'dotnet', 'git', 'ffmpeg', 'ffprobe', 'llbot', 'astrbot', 'maibot')) {
        $entry = [IO.Path]::GetFullPath($after.paths.$name)
        Assert-Relocation ($entry.StartsWith($root + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath $entry -PathType Leaf)) ('stale or missing executable: ' + $name)
    }
    $buildBase = [IO.Path]::GetFullPath((Join-Path $moved '.runtime/build')) + [IO.Path]::DirectorySeparatorChar
    foreach ($entry in @($after.sourceBuild.artifactDirectory, $after.sourceBuild.checksums) + @($after.sourceBuild.artifacts.PSObject.Properties.Value)) {
        Assert-Relocation ([IO.Path]::GetFullPath($entry).StartsWith($buildBase, [StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath $entry)) 'cached build products retain old absolute paths'
    }
    $environmentProbe = 'import pathlib,sys; root=pathlib.Path(sys.argv[1]).resolve(); assert pathlib.Path(sys.executable).resolve().is_relative_to(root); assert pathlib.Path(sys.prefix).resolve().is_relative_to(root); print(''PASS relocated private Python environment'')'
    foreach ($name in @('astrbot', 'maibot')) {
        $python = Join-Path $root ('runtime/uv-tools/' + $name + '/Scripts/python.exe')
        & $python -I -B -c $environmentProbe $root
        Assert-Relocation ($LASTEXITCODE -eq 0) ('the relocated Python environment could not run: ' + $name)
        & $after.paths.$name --version
        Assert-Relocation ($LASTEXITCODE -eq 0) ('the relocated installed launcher could not run: ' + $name)
    }
    & $after.paths.python (Join-Path $moved 'tools/suite/tests/smoke_llbot_runtime.py') --node $after.paths.llbotExecutable --core (Split-Path -Parent $after.paths.llbot)
    Assert-Relocation ($LASTEXITCODE -eq 0) 'the relocated LLBot core or local plugins could not run'
    & $after.paths.python (Join-Path $moved 'tools/suite/tests/smoke_native_runtimes.py') --suite-root $root
    Assert-Relocation ($LASTEXITCODE -eq 0) 'the relocated private Git or media tools could not run'
    $desktop = Get-Content -LiteralPath (Join-Path $relocatedQPetHome 'desktop/runtime.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    & $after.paths.python (Join-Path $moved 'tools/suite/tests/smoke_cooperative_runtime.py') `
        --maibot-python (Join-Path $root 'runtime/uv-tools/maibot/Scripts/python.exe') `
        --astrbot-python (Join-Path $root 'runtime/uv-tools/astrbot/Scripts/python.exe') `
        --qpet-dll $desktop.assembly --dotnet $desktop.dotnet
    Assert-Relocation ($LASTEXITCODE -eq 0) 'the actual cooperative chain failed after relocation'
    Assert-Relocation (!(Test-Path -LiteralPath $original)) 'the actual component runtimes recreated the old checkout path'
    Write-Output 'PASS moved full source installation: repaired private runtimes, reused verified artifacts, retained instance data and completed the actual cooperative chain without the original directory.'
} finally {
    # Restore the checkout path for Actions post-job cleanup. No further program
    # launch is attempted after restoring the disposable test workspace.
    if ($didMove) {
        # Reinstallation may have started new compiler servers. Release their
        # handles before restoring the checkout for Actions cleanup, even when
        # a later assertion fails. Never mask the original failure if shutdown
        # itself is unavailable after an interrupted reinstall.
        $relocatedDotnet = Join-Path $moved ($beforeState.paths.dotnet.Substring($original.Length).TrimStart('\', '/'))
        if (Test-Path -LiteralPath $relocatedDotnet -PathType Leaf) {
            $savedPreference = $ErrorActionPreference
            try {
                $ErrorActionPreference = 'Continue'
                & $relocatedDotnet build-server shutdown 2>&1 | Out-Null
            } catch {
                Write-Warning 'Could not stop relocated build servers during CI cleanup.'
            } finally { $ErrorActionPreference = $savedPreference }
        }
        Set-Location -LiteralPath $parent
        [Environment]::CurrentDirectory = $parent
        Move-QPetRelocationDirectory -Source $moved -Destination $original
        Set-Location -LiteralPath $original
    }
    [Environment]::CurrentDirectory = $processDirectory
}
