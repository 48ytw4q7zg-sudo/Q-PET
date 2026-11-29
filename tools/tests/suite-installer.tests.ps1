[CmdletBinding()]
param([switch]$WindowsLifecycle)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$module = Import-Module (Join-Path $repo 'tools\suite\QPetSuite.psm1') -Force -PassThru -DisableNameChecking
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
    $planText = & $shell -NoProfile -File (Join-Path $repo 'tools\Install-QPetSuite.ps1') -Root $planRoot -Plan -NoStart
    Assert-That ($LASTEXITCODE -eq 0) 'Plan should succeed.'
    $plan = ($planText | Out-String) | ConvertFrom-Json
    Assert-That (!$plan.modifiesFiles -and !$plan.performsDownloads -and !$plan.startAfterInstall) 'Plan flags must match actual behavior.'
    Assert-That (!(Test-Path -LiteralPath $planRoot)) 'Plan must not create the runtime directory.'
    Assert-That (@($plan.components).Count -eq 6) 'All six pinned components must be in the plan.'
    Assert-That ($plan.sourceMode -ceq 'Vendor') 'A fresh install must use local vendored source by default.'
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
if (Test-Path -LiteralPath $Root) { throw 'Preparing the environment must not create runtime files.' }
'@ | Set-Content -LiteralPath $environmentProbe -Encoding ASCII
    & $shell -NoProfile -File $environmentProbe -ModulePath (Join-Path $repo 'tools/suite/QPetSuite.psm1') -Root $planRoot
    Assert-That ($LASTEXITCODE -eq 0) 'Python startup must support Unicode on non-Chinese Windows consoles.'

    # A real controller copy must exclude ignored former installs and secrets,
    # rather than trusting gitignore (Copy-Item does not consult it).
    $copySource = Join-Path $testRoot 'controller source'
    foreach ($relative in @('tools/Install-QPetSuite.ps1', 'tools/Start-QPetSuite.ps1', 'tools/Stop-QPetSuite.ps1',
        'tools/Get-QPetSuiteStatus.ps1', 'tools/Set-QPetSuiteStartup.ps1', 'tools/suite/configure.py',
        'deploy/components.lock.json', 'deploy/suite.example.json', 'deploy/local/secret.txt', 'deploy/suite.json',
        'tools/suite/__pycache__/private.pyc', 'integrations/bridge/plugin.py', 'integrations/bridge/__pycache__/private.pyc')) {
        $fixture = Join-Path $copySource $relative
        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $fixture))
        [IO.File]::WriteAllText($fixture, 'fixture')
    }
    $copyTarget = Join-Path $testRoot 'controller target'
    Copy-QPetSuiteController $copyTarget $copySource
    Assert-That (Test-Path -LiteralPath (Join-Path $copyTarget 'control/integrations/bridge/plugin.py')) 'The bridge source must be deployed.'
    foreach ($relative in @('deploy/local', 'deploy/suite.json', 'tools/suite/__pycache__', 'integrations/bridge/__pycache__')) {
        Assert-That (!(Test-Path -LiteralPath (Join-Path $copyTarget ('control/' + $relative)))) 'Private/ignored data must never be copied into the controller.'
    }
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
    Write-Host 'Q-PET suite installer boundary tests passed.'
} finally {
    if (Test-Path -LiteralPath $testRoot) { Remove-Item -LiteralPath $testRoot -Recurse -Force }
}
