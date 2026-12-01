Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$script:SuiteSource = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$script:Utf8 = [Text.UTF8Encoding]::new($false)
. (Join-Path $PSScriptRoot 'QPetPythonIdentity.ps1')

function Get-QPetSuiteProperty {
    param($Object, [string]$Name, $Default = $null)
    if ($null -eq $Object) { return $Default }
    $property = $Object.PSObject.Properties[$Name]
    if ($null -eq $property) { return $Default }
    return $property.Value
}

function Get-QPetSuiteRelocation {
    param([string]$Root, $Installation)
    $pending = Read-QPetSuiteJson (Join-Path $Root 'state/relocation-pending.json')
    if ($pending) {
        if ((Get-QPetSuiteProperty $pending 'schemaVersion') -ne 1 -or
            !(Get-QPetSuiteProperty $pending 'previousRoot')) { throw 'Invalid pending suite relocation record.' }
        return $pending
    }
    $previousRoot = Get-QPetSuiteProperty $Installation 'root'
    if ($previousRoot -and [IO.Path]::GetFullPath($previousRoot).TrimEnd('\', '/') -ine [IO.Path]::GetFullPath($Root).TrimEnd('\', '/')) {
        return [pscustomobject]@{ schemaVersion = 1; previousRoot = $previousRoot }
    }
    return $null
}

function Assert-QPetSuiteInstallationLocation {
    param([string]$Root, $Installation)
    if (Get-QPetSuiteRelocation $Root $Installation) {
        throw 'This suite folder was moved or copied. Run Install-QPetSuite.cmd in the new project folder before starting it; programs from the previous location will not be launched.'
    }
}

function Assert-QPetSuiteGeneratedPath {
    param([string]$Root, [string]$Relative, [string[]]$AllowedDirectoryLinks = @(), [switch]$SkipChildren)
    $base = [IO.Path]::GetFullPath($Root).TrimEnd('\', '/')
    $path = [IO.Path]::GetFullPath((Join-Path $base $Relative))
    if (!$path.StartsWith($base + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'A generated runtime path must stay inside the suite directory.'
    }
    # Never follow junctions/symlinks while replacing generated environments.
    # Walk directories ourselves so PowerShell 5.1 cannot recurse into a link.
    $cursor = $path
    while ($cursor -and $cursor.Length -ge $base.Length) {
        $item = Get-Item -LiteralPath $cursor -Force -ErrorAction SilentlyContinue
        if ($item -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw ('Cannot repair a generated runtime through a file link: ' + $Relative + '. Use a normal project directory.')
        }
        if ($cursor -ieq $base) { break }
        $cursor = Split-Path -Parent $cursor
    }
    if (!$SkipChildren -and (Test-Path -LiteralPath $path -PathType Container)) {
        $directories = [Collections.Generic.Stack[string]]::new()
        $directories.Push($path)
        while ($directories.Count -gt 0) {
            foreach ($entry in [IO.Directory]::EnumerateFileSystemEntries($directories.Pop())) {
                $attributes = [IO.File]::GetAttributes($entry)
                if ($attributes -band [IO.FileAttributes]::ReparsePoint) {
                    # Only uv's individually validated top-level minor-version
                    # aliases are allowed. Never enter their linked target.
                    if ($entry -in $AllowedDirectoryLinks) { continue }
                    $relativeEntry = $entry.Substring($base.Length + 1).Replace('\', '/')
                    throw ('Cannot repair a generated runtime containing a file link: ' + $relativeEntry + '. Its target was not touched.')
                }
                if ($attributes -band [IO.FileAttributes]::Directory) { $directories.Push($entry) }
            }
        }
    }
    return $path
}

function Get-QPetSuiteRelocatedPythonAliases {
    param([string]$Root, $Relocation)
    $pythonRoot = Assert-QPetSuiteGeneratedPath $Root 'runtime/python' -SkipChildren
    if (!(Test-Path -LiteralPath $pythonRoot -PathType Container)) { return }
    foreach ($item in @(Get-ChildItem -LiteralPath $pythonRoot -Force)) {
        if (!($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { continue }
        $relative = 'runtime/python/' + $item.Name
        # uv uses Windows junctions for minor aliases, for example
        # cpython-3.13-windows-x86_64-none -> cpython-3.13.11-windows-x86_64-none.
        # These absolute links still point at the former root after a folder move.
        if ($item.Name -notmatch '^(cpython-3\.(?:12|13))-windows-x86_64-none$' -or
            (Get-QPetSuiteProperty $item 'LinkType') -notin @('Junction', 'SymbolicLink')) {
            throw ('Unsupported generated Python directory link: ' + $relative + '. Its target was not touched.')
        }
        $minor = $Matches[1]
        $targets = @(Get-QPetSuiteProperty $item 'Target')
        if ($targets.Count -ne 1 -or [string]::IsNullOrWhiteSpace([string]$targets[0])) {
            throw ('Cannot identify the private Python alias target: ' + $relative)
        }
        $targetText = [string]$targets[0]
        # Windows providers can return junction targets with an NT path prefix.
        if ($targetText.StartsWith('\\?\') -or $targetText.StartsWith('\??\')) { $targetText = $targetText.Substring(4) }
        if (![IO.Path]::IsPathRooted($targetText)) { $targetText = Join-Path $pythonRoot $targetText }
        $target = [IO.Path]::GetFullPath($targetText).TrimEnd('\', '/')
        $patchName = Split-Path -Leaf $target
        if ($patchName -notmatch ('^' + [regex]::Escape($minor) + '\.[0-9]+-windows-x86_64-none$')) {
            throw ('Unexpected private Python alias target: ' + $relative + '. Its target was not touched.')
        }
        $currentTarget = Join-Path $pythonRoot $patchName
        $previousTarget = [IO.Path]::GetFullPath((Join-Path $Relocation.previousRoot ('runtime/python/' + $patchName)))
        if ($target -ine $currentTarget -and $target -ine $previousTarget) {
            throw ('External Python alias target rejected: ' + $relative + '. Its target was not touched.')
        }
        $distribution = Get-Item -LiteralPath $currentTarget -Force -ErrorAction SilentlyContinue
        if (!$distribution -or !$distribution.PSIsContainer -or
            ($distribution.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            !(Test-Path -LiteralPath (Join-Path $currentTarget 'python.exe') -PathType Leaf)) {
            throw ('The copied private Python distribution is missing or linked: runtime/python/' + $patchName)
        }
        $item.FullName
    }
}

function Reset-QPetSuiteRelocatedPython {
    param([string]$Root, $Relocation)
    if (!$Relocation) { return }
    # uv --reinstall also replaces the private base interpreters. Validate that
    # location before allowing uv to perform any filesystem replacement.
    $aliases = @(Get-QPetSuiteRelocatedPythonAliases $Root $Relocation)
    [void](Assert-QPetSuiteGeneratedPath $Root 'runtime/python' -AllowedDirectoryLinks $aliases)
    $paths = @()
    foreach ($relative in @('runtime/uv-tools/astrbot', 'runtime/uv-tools/maibot',
        'runtime/bin/astrbot.exe', 'runtime/bin/maibot.exe',
        'state/installed-astrbot.json', 'state/installed-maibot.json')) {
        $paths += Assert-QPetSuiteGeneratedPath $Root $relative
    }
    # Keep the repair marker until the entire installation succeeds. Instance
    # settings, credentials, databases and the old root are never removed here.
    Write-QPetSuiteJson (Join-Path $Root 'state/relocation-pending.json') $Relocation
    foreach ($alias in $aliases) {
        # Windows Directory.Delete without recursion removes the junction entry.
        # POSIX represents even a dangling directory symlink as a file entry and
        # must use unlink (File.Delete). Neither operation visits the target.
        if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) { [IO.Directory]::Delete($alias, $false) }
        else { [IO.File]::Delete($alias) }
        # uv --reinstall recreates the alias against the new private base path.
    }
    foreach ($path in $paths) {
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
    }
}

function Complete-QPetSuiteRelocation {
    param([string]$Root, $Relocation, [string]$ShortcutPath)
    if (!$Relocation) { return }
    # Repair only an existing orphaned startup link. A copied installation must
    # not take over the original installation's still-valid login setting.
    if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT -and
        !(Test-Path -LiteralPath $Relocation.previousRoot)) {
        if (!$ShortcutPath) { $ShortcutPath = Join-Path ([Environment]::GetFolderPath('Startup')) 'Q-PET Suite.lnk' }
        if (Test-Path -LiteralPath $ShortcutPath -PathType Leaf) {
            $shell = New-Object -ComObject WScript.Shell
            try {
                $link = $shell.CreateShortcut($ShortcutPath)
                try {
                    $powerShell = Get-QPetSuitePowerShell
                    $oldController = Join-Path $Relocation.previousRoot 'control/tools/Start-QPetSuite.ps1'
                    $oldArguments = (@('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $oldController, '-Root', $Relocation.previousRoot) |
                        ForEach-Object { ConvertTo-QPetSuiteArgument $_ }) -join ' '
                    if ($link.TargetPath -ieq $powerShell -and $link.Arguments -ceq $oldArguments) {
                        $controller = Join-Path $Root 'control/tools/Start-QPetSuite.ps1'
                        if (!(Test-Path -LiteralPath $controller -PathType Leaf)) { throw 'The relocated startup controller is missing.' }
                        $link.Arguments = (@('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $controller, '-Root', $Root) |
                            ForEach-Object { ConvertTo-QPetSuiteArgument $_ }) -join ' '
                        $link.WorkingDirectory = $Root
                        $link.Save()
                    }
                } finally { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($link) }
            } finally { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($shell) }
        }
    }
    $pending = Join-Path $Root 'state/relocation-pending.json'
    if (Test-Path -LiteralPath $pending) { Remove-Item -LiteralPath $pending -Force }
}

function Get-QPetSuiteAnchorRoot {
    param([string]$Root)
    $full = [IO.Path]::GetFullPath($Root).TrimEnd('\', '/')
    $installed = Read-QPetSuiteJson (Join-Path $full 'state/install.json')
    $anchor = Get-QPetSuiteProperty $installed 'localUpdateRoot'
    if (!$anchor) { return $full }
    $anchor = [IO.Path]::GetFullPath($anchor).TrimEnd('\', '/')
    $generation = Split-Path -Leaf (Split-Path -Parent $full)
    if ($generation -cnotmatch '^[0-9a-f]{32}$' -or
        $full -ine [IO.Path]::GetFullPath((Join-Path $anchor ('updates/' + $generation + '/suite'))) -or
        (Get-QPetSuiteProperty $installed 'root') -ine $full) { throw 'Invalid local update generation binding.' }
    [void](Assert-QPetSuiteGeneratedPath $anchor ('updates/' + $generation + '/suite') -SkipChildren)
    $original = Read-QPetSuiteJson (Join-Path $anchor 'state/install.json')
    $owner = Read-QPetSuiteJson (Join-Path $full 'state/local-upstream-owner.json')
    if (!$original -or $original.root -ine $anchor -or $original.qpetHome -ine $installed.qpetHome) {
        throw 'Local update anchor does not match this installation.'
    }
    if (!$owner -or $owner.schemaVersion -ne 1 -or $owner.anchorRoot -ine $anchor -or $owner.generation -cne $generation) {
        throw 'Local update generation ownership is missing.'
    }
    return $anchor
}

function Resolve-QPetSuiteRoot {
    param([string]$Root, [switch]$IgnoreActivation)
    if ([string]::IsNullOrWhiteSpace($Root)) { $Root = $env:Q_PET_SUITE_ROOT }
    if ([string]::IsNullOrWhiteSpace($Root)) {
        $base = [Environment]::GetFolderPath('LocalApplicationData')
        if ([string]::IsNullOrWhiteSpace($base)) { throw 'Cannot locate the current user application-data directory.' }
        $Root = Join-Path $base 'Q-PET\suite'
    }
    $full = [IO.Path]::GetFullPath($Root).TrimEnd([IO.Path]::DirectorySeparatorChar, [IO.Path]::AltDirectorySeparatorChar)
    $forbidden = @([IO.Path]::GetPathRoot($full), [Environment]::GetFolderPath('UserProfile'),
        [Environment]::GetFolderPath('Windows'), [Environment]::GetFolderPath('System'))
    foreach ($item in $forbidden) {
        if ($item -and $full -eq $item.TrimEnd('\', '/')) { throw 'Choose a dedicated Q-PET suite directory, not a system or profile root.' }
    }
    if ($IgnoreActivation) { return $full }
    $anchor = Get-QPetSuiteAnchorRoot $full
    $pointer = Read-QPetSuiteJson (Join-Path $anchor 'state/local-upstream-active.json')
    if (!$pointer) { return $anchor }
    $generation = Get-QPetSuiteProperty $pointer 'generation'
    if ((Get-QPetSuiteProperty $pointer 'schemaVersion') -ne 1 -or $generation -cnotmatch '^[0-9a-f]{32}$' -or
        (Get-QPetSuiteProperty $pointer 'anchorRoot') -ine $anchor) { throw 'Invalid local update activation record.' }
    $original = Read-QPetSuiteJson (Join-Path $anchor 'state/install.json')
    if ((Get-QPetSuiteProperty $pointer 'qpetHome') -ine $original.qpetHome -or
        (Get-QPetSuiteProperty $pointer 'sourceCommit') -cnotmatch '^[0-9a-f]{40}$') { throw 'Invalid local update activation provenance.' }
    $active = [IO.Path]::GetFullPath((Join-Path $anchor ('updates/' + $generation + '/suite')))
    if ((Get-QPetSuiteProperty $pointer 'activeRoot') -ine $active -or (Get-QPetSuiteAnchorRoot $active) -ine $anchor) {
        throw 'Local update activation escaped the managed generation directory.'
    }
    return $active
}

function Assert-QPetSuiteWindows {
    if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT -or ![Environment]::Is64BitOperatingSystem) {
        throw 'The integrated installer and process controls require Windows x64. Use -Plan for an offline preview.'
    }
}

function Initialize-QPetSuiteRoot {
    param([string]$Root)
    Assert-QPetSuiteWindows
    $markerPath = Join-Path $Root 'state\owner.json'
    $marker = Read-QPetSuiteJson $markerPath
    if ($marker) {
        if ((Get-QPetSuiteProperty $marker 'application') -cne 'Q-PET Suite' -or
            (Get-QPetSuiteProperty $marker 'schemaVersion') -ne 1) { throw 'The chosen runtime directory belongs to another application.' }
    } elseif (Test-Path -LiteralPath $Root) {
        if (@(Get-ChildItem -LiteralPath $Root -Force).Count -gt 0) {
            throw 'Choose an empty dedicated runtime directory. The installer will not change permissions on an existing unrelated directory.'
        }
    }
    [void][IO.Directory]::CreateDirectory($Root)
    $currentUser = [Security.Principal.WindowsIdentity]::GetCurrent().User
    $acl = Get-Acl -LiteralPath $Root
    $acl.SetAccessRuleProtection($true, $false)
    $inheritance = [Security.AccessControl.InheritanceFlags]'ContainerInherit, ObjectInherit'
    $principals = @($currentUser, [Security.Principal.SecurityIdentifier]::new('S-1-5-18'),
        [Security.Principal.SecurityIdentifier]::new('S-1-5-32-544'))
    foreach ($principal in $principals) {
        $rule = [Security.AccessControl.FileSystemAccessRule]::new($principal,
            [Security.AccessControl.FileSystemRights]::FullControl, $inheritance,
            [Security.AccessControl.PropagationFlags]::None, [Security.AccessControl.AccessControlType]::Allow)
        [void]$acl.AddAccessRule($rule)
    }
    # DirectoryInfo.SetAccessControl persists DirectorySecurity (DACL) without
    # PowerShell 5.1 Set-Acl's SACL write path, which can require
    # SeSecurityPrivilege for an ordinary user on some Windows builds.
    ([IO.DirectoryInfo]::new($Root)).SetAccessControl($acl)
    if (!$marker) {
        Write-QPetSuiteJson $markerPath @{ schemaVersion = 1; application = 'Q-PET Suite'; createdAt = [DateTime]::UtcNow.ToString('o') }
    }
}

function Read-QPetSuiteJson {
    param([string]$Path, [int]$MaxBytes = 2MB)
    if (!(Test-Path -LiteralPath $Path -PathType Leaf)) { return $null }
    if ((Get-Item -LiteralPath $Path -Force).Length -gt $MaxBytes) { throw "Unexpectedly large state file: $Path" }
    return [IO.File]::ReadAllText($Path, $script:Utf8) | ConvertFrom-Json
}

function Write-QPetSuiteJson {
    param([string]$Path, $Value)
    $directory = Split-Path -Parent $Path
    [void][IO.Directory]::CreateDirectory($directory)
    $temporary = Join-Path $directory ([guid]::NewGuid().ToString('N') + '.tmp')
    try {
        [IO.File]::WriteAllText($temporary, ($Value | ConvertTo-Json -Depth 30), $script:Utf8)
        if (Test-Path -LiteralPath $Path) { [IO.File]::Replace($temporary, $Path, [NullString]::Value) }
        else { [IO.File]::Move($temporary, $Path) }
    } finally { if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary -Force } }
}

function Enter-QPetSuiteLock {
    param([string]$Root)
    $state = Join-Path $Root 'state'
    [void][IO.Directory]::CreateDirectory($state)
    try {
        return [IO.File]::Open((Join-Path $state 'control.lock'), [IO.FileMode]::OpenOrCreate,
            [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
    } catch [IO.IOException] { throw 'Another Q-PET suite installation or lifecycle operation is in progress. Wait for it to finish.' }
}

function Get-QPetSuiteManifest {
    $manifest = Read-QPetSuiteJson (Join-Path $script:SuiteSource 'deploy\components.lock.json')
    if ($null -eq $manifest -or $manifest.schemaVersion -ne 1) { throw 'Missing or unsupported deploy/components.lock.json.' }
    foreach ($id in @('llbot', 'astrbot', 'maibot', 'ntqq', 'onebot11', 'maiOneBot')) {
        $component = Get-QPetSuiteProperty $manifest.components $id
        if (!$component -or $component.artifact.sha256 -notmatch '^[0-9a-fA-F]{64}$') { throw "Invalid pinned artifact for $id." }
        Assert-QPetSuiteDownloadUrl $component.artifact.url
        if ([IO.Path]::GetFileName($component.artifact.filename) -cne $component.artifact.filename -or $component.artifact.filename -match '[\\/]') {
            throw "Invalid artifact filename for $id."
        }
    }
    foreach ($id in @('git', 'ffmpeg')) {
        Assert-QPetSuiteRuntimeSpec $id (Get-QPetSuiteProperty $manifest.bootstrap $id)
    }
    [void](Get-QPetSuiteToolchain $manifest)
    return $manifest
}

function Get-QPetSuiteToolchain {
    param($Manifest)
    foreach ($id in @('node', 'dotnet')) {
        Assert-QPetSuiteRuntimeSpec $id (Get-QPetSuiteProperty $Manifest.dependencies $id)
    }
    $python = Get-QPetSuiteProperty $Manifest.dependencies 'python'
    if (!$python -or (Get-QPetSuiteProperty $python 'uvVersion') -cne $Manifest.bootstrap.uv.version) {
        throw 'The pinned Python download table must match the pinned uv version.'
    }
    foreach ($id in @('astrbot', 'maibot')) {
        $version = Get-QPetSuiteProperty (Get-QPetSuiteProperty $Manifest.components $id) 'python' ''
        $runtime = Get-QPetSuiteProperty (Get-QPetSuiteProperty $python 'runtimes') $version
        if ($version -notmatch '^3\.[0-9]+\.[0-9]+$' -or !$runtime -or
            (Get-QPetSuiteProperty $runtime 'sha256' '') -notmatch '^[0-9a-fA-F]{64}$') {
            throw ('Missing exact pinned Python build: ' + $id)
        }
        Assert-QPetSuiteDownloadUrl $runtime.url
    }
    return [pscustomobject]@{ node = $Manifest.dependencies.node.version; dotnet = $Manifest.dependencies.dotnet.version
        uv = $Manifest.bootstrap.uv.version; astrbotPython = $Manifest.components.astrbot.python; maibotPython = $Manifest.components.maibot.python }
}

function Assert-QPetSuiteDownloadUrl {
    param([string]$Url)
    $address = [uri]$Url
    $hosts = @('github.com', 'codeload.github.com', 'registry.npmjs.org', 'files.pythonhosted.org',
        'nodejs.org', 'builds.dotnet.microsoft.com', 'download.visualstudio.microsoft.com')
    if (!$address.IsAbsoluteUri -or $address.Scheme -cne 'https' -or $address.UserInfo -or
        $address.Host -notin $hosts) { throw 'An installer download must use an approved upstream HTTPS host.' }
}

function Get-QPetSuiteDownload {
    param([string]$Root, [string]$Url, [string]$Filename, [string]$Hash,
        [ValidateSet('SHA256', 'SHA512')][string]$Algorithm = 'SHA256')
    Assert-QPetSuiteDownloadUrl $Url
    $length = if ($Algorithm -eq 'SHA256') { 64 } else { 128 }
    if ($Hash -notmatch ('^[0-9a-fA-F]{' + $length + '}$')) { throw 'Missing upstream download checksum.' }
    if ([IO.Path]::GetFileName($Filename) -cne $Filename -or $Filename -match '[\\/]') { throw 'Invalid download filename.' }
    $cache = Join-Path $Root 'cache'
    [void][IO.Directory]::CreateDirectory($cache)
    $destination = Join-Path $cache $Filename
    if (Test-Path -LiteralPath $destination) {
        if ((Get-FileHash -LiteralPath $destination -Algorithm $Algorithm).Hash -ieq $Hash) { return $destination }
        Remove-Item -LiteralPath $destination -Force
    }
    $partial = $destination + '.' + [guid]::NewGuid().ToString('N') + '.partial'
    try {
        Write-Host "Downloading $Filename ..."
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $Url -OutFile $partial -UseBasicParsing -TimeoutSec 900
        if ((Get-FileHash -LiteralPath $partial -Algorithm $Algorithm).Hash -ine $Hash) { throw "Checksum mismatch: $Filename. The file was not installed." }
        [IO.File]::Move($partial, $destination)
        return $destination
    } finally { if (Test-Path -LiteralPath $partial) { Remove-Item -LiteralPath $partial -Force } }
}

function Expand-QPetSuiteZip {
    param([string]$Archive, [string]$Destination)
    # Windows PowerShell 5.1 does not resolve ZipArchive/ZipArchiveMode from
    # FileSystem's assembly reference until Compression is explicitly loaded.
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $base = [IO.Path]::GetFullPath($Destination).TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
    [void][IO.Directory]::CreateDirectory($base)
    $zip = [IO.Compression.ZipFile]::OpenRead($Archive)
    try {
        foreach ($entry in $zip.Entries) {
            $name = $entry.FullName.Replace('\', '/')
            if ($name -match '(^/|^[A-Za-z]:|(^|/)\.\.(/|$))' -or $name.Contains(':')) { throw 'Unsafe path inside downloaded archive.' }
            $mode = ($entry.ExternalAttributes -shr 16) -band 0xF000
            if ($mode -eq 0xA000) { throw 'Symbolic links in downloaded ZIP archives are not supported.' }
            $target = [IO.Path]::GetFullPath((Join-Path $base $name))
            if (!$target.StartsWith($base, [StringComparison]::OrdinalIgnoreCase)) { throw 'Archive path escapes its destination.' }
            if ($name.EndsWith('/')) { [void][IO.Directory]::CreateDirectory($target); continue }
            [void][IO.Directory]::CreateDirectory((Split-Path -Parent $target))
            $inputStream = $entry.Open()
            try {
                $outputStream = [IO.File]::Open($target, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
                try { $inputStream.CopyTo($outputStream) } finally { $outputStream.Dispose() }
            } finally { $inputStream.Dispose() }
        }
    } finally { $zip.Dispose() }
}

function Invoke-QPetSuiteNative {
    param([string]$Executable, [string[]]$Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Command failed (exit $LASTEXITCODE): $([IO.Path]::GetFileName($Executable))" }
}

function Get-QPetSuiteSourceProvenance {
    param([string]$Repository, [string]$Git)
    $unknown = [pscustomobject]@{ commit = ''; dirty = $null }
    # A ZIP directory can sit inside another checkout. Never attribute the
    # enclosing repository's HEAD to that ZIP or trust a loose version file.
    if (!(Test-Path -LiteralPath (Join-Path $Repository '.git')) -or
        !(Test-Path -LiteralPath $Git -PathType Leaf)) { return $unknown }
    try {
        $top = (& $Git -C $Repository rev-parse --show-toplevel 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($top) -or
            [IO.Path]::GetFullPath($top).TrimEnd('\', '/') -ine [IO.Path]::GetFullPath($Repository).TrimEnd('\', '/')) { return $unknown }
        $commit = (& $Git -C $Repository rev-parse HEAD 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -ne 0 -or $commit -cnotmatch '^[a-f0-9]{40}$') { return $unknown }
        $changes = (& $Git -C $Repository status --porcelain --untracked-files=normal 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) { return $unknown }
        return [pscustomobject]@{ commit = $commit; dirty = ![string]::IsNullOrWhiteSpace($changes) }
    } catch { return $unknown }
}

function Copy-QPetSuiteController {
    param([string]$Root, [string]$Repository)
    $controller = Join-Path $Root 'control'
    $files = @('tools/Install-QPetSuite.ps1', 'tools/Start-QPetSuite.ps1', 'tools/Stop-QPetSuite.ps1',
        'tools/Get-QPetSuiteStatus.ps1', 'tools/Set-QPetSuiteStartup.ps1', 'deploy/components.lock.json', 'deploy/suite.example.json',
        'deploy/upstream-policy.json', 'tools/Update-QPetSuite.ps1', 'tools/release_request.py', 'tools/source_redactions.py')
    # Keep deploy/local, deploy/suite.json, caches and runtime data out of the
    # installed controller even when they exist in the developer checkout.
    foreach ($path in @(Get-ChildItem -LiteralPath (Join-Path $Repository 'tools/suite') -File -Force)) {
        if ($path.Extension -in @('.ps1', '.psm1', '.py', '.md')) { $files += 'tools/suite/' + $path.Name }
    }
    foreach ($path in @(Get-ChildItem -LiteralPath (Join-Path $Repository 'tools/upstream') -File -Force)) {
        if ($path.Extension -in @('.ps1', '.py')) { $files += 'tools/upstream/' + $path.Name }
    }
    foreach ($directory in @('third_party', 'integrations', 'contracts', 'personas')) {
        $base = Join-Path $Repository $directory
        if (!(Test-Path -LiteralPath $base -PathType Container)) { continue }
        foreach ($path in @(Get-ChildItem -LiteralPath $base -Recurse -File -Force)) {
            $relative = $path.FullName.Substring($Repository.TrimEnd('\', '/').Length + 1).Replace('\', '/')
            if ($relative -match '(^|/)(\.git|\.runtime|node_modules|\.venv|__pycache__|\.env)(/|$)' -or
                $path.Extension -in @('.pyc', '.pyo')) { continue }
            if ($path.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Controller source must not contain file links.' }
            $files += $relative
        }
    }
    foreach ($relative in $files) {
        $source = Join-Path $Repository $relative
        if ((Get-Item -LiteralPath $source -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Controller source must not contain file links.' }
        $destination = Join-Path $controller $relative
        if ([IO.Path]::GetFullPath($source) -ieq [IO.Path]::GetFullPath($destination)) { continue }
        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $destination))
        Copy-Item -LiteralPath $source -Destination $destination -Force
    }
}

function Install-QPetSuiteBridges {
    param([string]$Root, [string]$Repository)
    $installed = [ordered]@{}
    $specs = @(
        @{ id = 'maibotBridge'; source = 'integrations/maibot-qpet-bridge'; target = 'instances/maibot/plugins/qpet-cooperation-bridge'; required = @('plugin.py', '_manifest.json') },
        @{ id = 'astrbotBridge'; source = 'integrations/astrbot_plugin_qpet'; target = 'instances/astrbot/data/plugins/astrbot_plugin_qpet'; required = @('main.py', 'metadata.yaml') }
    )
    foreach ($spec in $specs) {
        $source = Join-Path $Repository $spec.source
        $destination = Join-Path $Root $spec.target
        $markerPath = Join-Path $destination '.qpet-managed.json'
        foreach ($name in $spec.required) {
            if (!(Test-Path -LiteralPath (Join-Path $source $name) -PathType Leaf)) { throw ('Missing Q-PET bridge source: ' + $spec.source + '/' + $name) }
        }
        if (Test-Path -LiteralPath $destination) {
            $marker = Read-QPetSuiteJson $markerPath
            if (!$marker -or $marker.id -cne $spec.id) { throw ('An unmanaged plugin occupies the Q-PET bridge directory: ' + $spec.target) }
        }
        [void][IO.Directory]::CreateDirectory($destination)
        $hashes = [ordered]@{}
        foreach ($file in @(Get-ChildItem -LiteralPath $source -Recurse -File -Force)) {
            $relative = $file.FullName.Substring($source.TrimEnd('\', '/').Length + 1).Replace('\', '/')
            if ($relative -match '(^|/)(__pycache__|\.git|node_modules|\.venv)(/|$)' -or $file.Extension -in @('.pyc', '.pyo')) { continue }
            if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Bridge code must not contain file links.' }
            $target = Join-Path $destination $relative
            [void][IO.Directory]::CreateDirectory((Split-Path -Parent $target))
            Copy-Item -LiteralPath $file.FullName -Destination $target -Force
            $hashes[$relative] = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLowerInvariant()
        }
        # Only source files are overwritten: plugin-created settings, data and
        # logs not present in the repository are retained across upgrades.
        Write-QPetSuiteJson $markerPath @{ schemaVersion = 1; id = $spec.id; files = $hashes; installedAt = [DateTime]::UtcNow.ToString('o') }
        $installed[$spec.id] = $destination
    }
    return [pscustomobject]$installed
}

function Set-QPetSuiteEnvironment {
    param([string]$Root, $Installation)
    if (Get-QPetSuiteProperty $Installation 'root') { Assert-QPetSuiteInstallationLocation $Root $Installation }
    $env:Q_PET_SUITE_ROOT = $Root
    $env:POWERSHELL_TELEMETRY_OPTOUT = '1'
    $env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
    $env:DOTNET_SKIP_FIRST_TIME_EXPERIENCE = '1'
    $env:YARN_ENABLE_TELEMETRY = '0'
    $env:BUN_TELEMETRY_DISABLE = '1'
    $env:DO_NOT_TRACK = '1'
    # Windows PowerShell may pipe native output through an ANSI console. MaiBot
    # emits Chinese during init/startup, so pin Python's file and stream encodings
    # rather than inheriting cp1252/cp936 from the user's Windows language.
    $env:PYTHONUTF8 = '1'
    $env:PYTHONIOENCODING = 'utf-8'
    # Keep the sealed managed interpreter tree unchanged by ordinary imports.
    # User plugin sources and writable component environments remain separate.
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $env:Q_PET_SUITE_CONFIG = Join-Path $Root 'config/suite.json'
    $env:UV_TOOL_DIR = Join-Path $Root 'runtime\uv-tools'
    $env:UV_TOOL_BIN_DIR = Join-Path $Root 'runtime\bin'
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $Root 'runtime\python'
    $env:UV_PYTHON_BIN_DIR = Join-Path $Root 'runtime\bin'
    $env:UV_MANAGED_PYTHON = '1'
    $env:UV_CACHE_DIR = Join-Path $Root 'cache/uv'
    $env:npm_config_cache = Join-Path $Root 'cache/npm'
    $env:YARN_GLOBAL_FOLDER = Join-Path $Root 'cache/yarn'
    $env:BUN_INSTALL_CACHE_DIR = Join-Path $Root 'cache/bun'
    $env:ELECTRON_CACHE = Join-Path $Root 'cache/electron'
    $env:NUGET_PACKAGES = Join-Path $Root 'cache/nuget'
    $env:DOTNET_CLI_HOME = Join-Path $Root 'runtime/dotnet-home'
    # Upstream environment overrides take precedence over current-directory/config
    # defaults. Confine managed instances even when another Bot set these globally.
    $env:ASTRBOT_ROOT = Join-Path $Root 'instances\astrbot'
    $env:HTTP_HOST = '127.0.0.1'
    $paths = @($env:UV_TOOL_BIN_DIR)
    if ($Installation) {
        $qpetHome = Get-QPetSuiteProperty $Installation 'qpetHome'
        if ($qpetHome) { $env:Q_PET_HOME = $qpetHome }
        foreach ($name in @('uv', 'node', 'dotnet', 'git', 'ffmpeg', 'ffprobe')) {
            $path = Get-QPetSuiteProperty $Installation.paths $name
            if ($path) { $paths += Split-Path -Parent $path }
        }
        $dotnet = Get-QPetSuiteProperty $Installation.paths 'dotnet'
        if ($dotnet) { $env:DOTNET_ROOT = Split-Path -Parent $dotnet }
    }
    $env:PATH = (($paths | Select-Object -Unique) -join [IO.Path]::PathSeparator) + [IO.Path]::PathSeparator + $env:PATH
}

function Assert-QPetSuiteRuntimeSpec {
    param([ValidateSet('git', 'ffmpeg', 'node', 'dotnet', 'uv')][string]$Id, $Spec)
    $version = Get-QPetSuiteProperty $Spec 'version'
    $artifact = Get-QPetSuiteProperty $Spec 'artifact'
    $hashField = if ($Id -eq 'dotnet') { 'sha512' } else { 'sha256' }
    $hashLength = if ($Id -eq 'dotnet') { 128 } else { 64 }
    if (!$version -or $version -notmatch '^[0-9][0-9A-Za-z.+-]*$' -or !$artifact -or
        (Get-QPetSuiteProperty $artifact 'kind') -cne 'zip' -or
        (Get-QPetSuiteProperty $artifact $hashField '') -notmatch ('^[0-9a-fA-F]{' + $hashLength + '}$')) {
        throw ('Invalid pinned native runtime: ' + $Id)
    }
    if ($Id -in @('node', 'dotnet') -and ($version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+$' -or
        $version.Split('.')[0] -cne [string](Get-QPetSuiteProperty $Spec 'major'))) {
        throw ('An exact reviewed version in the supported major family is required: ' + $Id)
    }
    Assert-QPetSuiteDownloadUrl $artifact.url
    if ([IO.Path]::GetFileName($artifact.filename) -cne $artifact.filename -or $artifact.filename -match '[\\/]') {
        throw ('Invalid native runtime archive filename: ' + $Id)
    }
    $required = @(Get-QPetSuiteProperty $Spec 'requiredFiles' @())
    $entry = Get-QPetSuiteProperty $Spec 'entryPoint'
    if (!$entry -or $entry -cnotin $required -or $required.Count -eq 0) { throw ('Missing native runtime entry points: ' + $Id) }
    if ($Id -eq 'ffmpeg' -and (Get-QPetSuiteProperty $Spec 'probeEntryPoint') -cnotin $required) {
        throw 'The pinned FFmpeg package must also supply ffprobe.'
    }
    $archiveRoot = Get-QPetSuiteProperty $Spec 'archiveRoot' ''
    foreach ($relative in @($required) + @($archiveRoot)) {
        if ($relative -and ([IO.Path]::IsPathRooted($relative) -or
            $relative -match '(^[\\/]|:|(^|[\\/])\.\.([\\/]|$))')) {
            throw ('Native runtime package paths must be relative: ' + $Id)
        }
    }
}

function Install-QPetSuiteArchiveRuntime {
    param([string]$Root, [ValidateSet('git', 'ffmpeg', 'node', 'dotnet', 'uv')][string]$Id, $Spec)
    Assert-QPetSuiteRuntimeSpec $Id $Spec
    $versionDirectory = if ($Id -eq 'node') { 'v' + $Spec.version } else { $Spec.version }
    $relativeTarget = 'runtime/' + $Id + '/' + $versionDirectory
    $target = Assert-QPetSuiteGeneratedPath $Root $relativeTarget
    $markerName = '.qpet-runtime.json'
    $required = @($Spec.requiredFiles)
    $algorithm = if ($Id -eq 'dotnet') { 'SHA512' } else { 'SHA256' }
    $archiveHash = Get-QPetSuiteProperty $Spec.artifact $algorithm.ToLowerInvariant()
    $recordHashField = 'archive' + $algorithm.Substring(0, 1) + $algorithm.Substring(1).ToLowerInvariant()
    $fullReceipt = $Id -in @('node', 'dotnet', 'uv')
    $receiptSchema = if ($fullReceipt) { 2 } else { 1 }
    $legacy = $false
    if (Test-Path -LiteralPath $target) {
        # SDK archives contain thousands of files; only this content receipt
        # needs a larger bounded document than normal user/state JSON.
        $record = Read-QPetSuiteJson (Join-Path $target $markerName) -MaxBytes 16MB
        $legacy = $fullReceipt -and !(Test-Path -LiteralPath (Join-Path $target $markerName))
        if (!$legacy -and (!$record -or (Get-QPetSuiteProperty $record 'schemaVersion') -ne $receiptSchema -or (Get-QPetSuiteProperty $record 'id') -cne $Id -or
            (Get-QPetSuiteProperty $record 'version') -cne $Spec.version -or
            (Get-QPetSuiteProperty $record $recordHashField) -ine $archiveHash)) {
            throw ('An unverified native runtime already exists at ' + $relativeTarget + '. It was not overwritten.')
        }
        # These are relative paths and content hashes only; the record remains
        # valid after moving the project. Never reuse an old absolute executable.
        if (!$legacy) {
            $hashes = Get-QPetSuiteProperty $record 'files'
            $verifiedFiles = if ($fullReceipt -and $hashes) { @($hashes.PSObject.Properties.Name) } else { $required }
            if (@($required | Where-Object { $_ -cnotin $verifiedFiles }).Count -gt 0) { throw ('The managed ' + $Id + ' content receipt is incomplete.') }
            foreach ($relative in $verifiedFiles) {
                if ([IO.Path]::IsPathRooted($relative) -or $relative -match '(^[\\/]|:|(^|[\\/])\.\.([\\/]|$))') {
                    throw 'A native runtime receipt contains an unsafe file path.'
                }
                $path = Join-Path $target $relative
                $expected = Get-QPetSuiteProperty $hashes $relative ''
                if (!(Test-Path -LiteralPath $path -PathType Leaf) -or $expected -notmatch '^[0-9a-fA-F]{64}$' -or
                    (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ine $expected) {
                    throw ('The managed ' + $Id + ' package is incomplete or changed: ' + $relativeTarget + '/' + $relative)
                }
            }
            return $target
        }
    }
    [void](Assert-QPetSuiteGeneratedPath $Root 'cache' -SkipChildren)
    $archive = Get-QPetSuiteDownload $Root $Spec.artifact.url $Spec.artifact.filename $archiveHash $algorithm
    $staging = Join-Path $Root ('cache/native-' + $Id + '-' + [guid]::NewGuid().ToString('N'))
    try {
        Expand-QPetSuiteZip $archive $staging
        $archiveRoot = Get-QPetSuiteProperty $Spec 'archiveRoot' ''
        $source = if ($archiveRoot) { Join-Path $staging $archiveRoot } else { $staging }
        if ($Id -eq 'uv') {
            $candidates = @(Get-ChildItem -LiteralPath $staging -Filter uv.exe -File -Recurse)
            if ($candidates.Count -ne 1) { throw 'The official uv package does not contain exactly one uv.exe.' }
            $source = $candidates[0].DirectoryName
        }
        $hashes = [ordered]@{}
        foreach ($relative in $required) {
            $path = Join-Path $source $relative
            if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw ('The verified ' + $Id + ' ZIP is missing ' + $relative) }
            $hashes[$relative] = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
        }
        # Earlier uv installers copied only the two self-contained binaries.
        # Verify both against the official ZIP without adding/deleting files.
        if ($fullReceipt -and !($legacy -and $Id -eq 'uv')) {
            foreach ($file in @(Get-ChildItem -LiteralPath $source -File -Recurse -Force)) {
                $relative = $file.FullName.Substring($source.TrimEnd('\', '/').Length + 1).Replace('\', '/')
                if ($relative -ceq $markerName) { throw 'The upstream ZIP must not supply a Q-PET runtime receipt.' }
                $hashes[$relative] = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
            }
        }
        $record = @{ schemaVersion = $receiptSchema; id = $Id; version = $Spec.version; files = $hashes }
        $record[$recordHashField] = $archiveHash
        if ($legacy) {
            # Older installers used the same version directories without a
            # receipt. Compare every official file before adopting one. Keep
            # additional files and all other versions; never overlay this tree.
            foreach ($relative in $hashes.Keys) {
                $existing = Join-Path $target $relative
                if (!(Test-Path -LiteralPath $existing -PathType Leaf) -or
                    (Get-FileHash -LiteralPath $existing -Algorithm SHA256).Hash -ine $hashes[$relative]) {
                    throw ('The unverified legacy ' + $Id + ' package is incomplete or changed: ' + $relativeTarget + '/' + $relative + '. It was not overwritten.')
                }
            }
            Write-QPetSuiteJson (Join-Path $target $markerName) $record
            return $target
        }
        Write-QPetSuiteJson (Join-Path $source $markerName) $record
        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $target))
        # Preserve the entire verified upstream distribution: Git needs its
        # bundled DLLs/helpers, and both archives carry licensing documentation.
        [IO.Directory]::Move($source, $target)
    } finally { if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force } }
    return $target
}

function Install-QPetSuiteGit {
    param([string]$Root, $Manifest)
    $target = Install-QPetSuiteArchiveRuntime $Root 'git' $Manifest.bootstrap.git
    return (Join-Path $target $Manifest.bootstrap.git.entryPoint)
}

function Install-QPetSuiteFfmpeg {
    param([string]$Root, $Manifest)
    $spec = $Manifest.bootstrap.ffmpeg
    $target = Install-QPetSuiteArchiveRuntime $Root 'ffmpeg' $spec
    return [pscustomobject]@{ ffmpeg = (Join-Path $target $spec.entryPoint); ffprobe = (Join-Path $target $spec.probeEntryPoint) }
}

function Install-QPetSuiteUv {
    param([string]$Root, $Manifest)
    $spec = [pscustomobject]@{ version = $Manifest.bootstrap.uv.version; artifact = $Manifest.bootstrap.uv.artifact
        entryPoint = 'uv.exe'; requiredFiles = @('uv.exe', 'uvx.exe') }
    $target = Install-QPetSuiteArchiveRuntime $Root 'uv' $spec
    return (Join-Path $target 'uv.exe')
}

function Install-QPetSuiteNode {
    param([string]$Root, $Manifest)
    $spec = $Manifest.dependencies.node
    $target = Install-QPetSuiteArchiveRuntime $Root 'node' $spec
    return (Join-Path $target $spec.entryPoint)
}

function Install-QPetSuiteDotnet {
    param([string]$Root, $Manifest)
    $spec = $Manifest.dependencies.dotnet
    $target = Install-QPetSuiteArchiveRuntime $Root 'dotnet' $spec
    return (Join-Path $target $spec.entryPoint)
}

function Get-QPetSuiteInstalledToolchainVersions {
    param($Paths, $Manifest)
    $pins = Get-QPetSuiteToolchain $Manifest
    $versions = [ordered]@{}
    foreach ($id in @('node', 'uv', 'dotnet')) {
        $executable = Get-QPetSuiteProperty $Paths $id
        if (!$executable -and $id -eq 'dotnet') { continue }
        if (!$executable) { throw ('Missing pinned build tool: ' + $id) }
        $actual = (Invoke-QPetSuiteNative $executable @('--version') | Out-String).Trim()
        $expected = Get-QPetSuiteProperty $pins $id
        if ($id -eq 'node') { $expected = 'v' + $expected }
        if ($id -eq 'uv') {
            if ($actual -cnotmatch ('^uv ' + [regex]::Escape($expected) + '(?:\s|$)')) { throw 'The active uv version does not match the pinned toolchain.' }
        } elseif ($actual -cne $expected) { throw ('The active ' + $id + ' version does not match the pinned toolchain.') }
        $versions[$id] = $actual
    }
    return $versions
}

function Test-QPetSuitePythonComponentRuntime {
    param([string]$Root, [ValidateSet('astrbot', 'maibot')][string]$Id, [string]$Version)
    if ($Version -notmatch '^3\.[0-9]+\.[0-9]+$') { throw 'A component must select an exact pinned Python version.' }
    $python = Assert-QPetSuiteGeneratedPath $Root ('runtime/uv-tools/' + $Id + '/Scripts/python.exe') -SkipChildren
    if (!(Test-Path -LiteralPath $python -PathType Leaf)) { return $false }
    # A Windows venv launcher can itself be inside this root while pyvenv.cfg
    # still refers to an external or previous installation's base interpreter.
    # Keep double quotes out of the native -c argument: Windows PowerShell 5.1
    # otherwise strips them while constructing the process command line.
    $probe = "import json,sys; print(json.dumps({'version':'.'.join(map(str,sys.version_info[:3])),'prefix':sys.prefix,'base':sys._base_executable}))"
    $actual = (Invoke-QPetSuiteNative $python @('-I', '-B', '-c', $probe) | Out-String).Trim() | ConvertFrom-Json
    if ((Get-QPetSuiteProperty $actual 'version') -cne $Version) { return $false }
    $prefix = Get-QPetSuiteProperty $actual 'prefix' ''
    $base = Get-QPetSuiteProperty $actual 'base' ''
    if (!$prefix -or !$base) { return $false }
    $expectedPrefix = [IO.Path]::GetFullPath((Join-Path $Root ('runtime/uv-tools/' + $Id))).TrimEnd('\', '/')
    if ([IO.Path]::GetFullPath($prefix).TrimEnd('\', '/') -ine $expectedPrefix) { return $false }
    $base = [IO.Path]::GetFullPath($base)
    $privatePython = [IO.Path]::GetFullPath((Join-Path $Root 'runtime/python')).TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
    if (!$base.StartsWith($privatePython, [StringComparison]::OrdinalIgnoreCase) -or
        !(Test-Path -LiteralPath $base -PathType Leaf)) { return $false }
    $relative = $base.Substring([IO.Path]::GetFullPath($Root).TrimEnd('\', '/').Length + 1)
    [void](Assert-QPetSuiteGeneratedPath $Root $relative -SkipChildren)
    return $true
}

function Install-QPetSuitePython {
    param([string]$Root, [string]$Uv, $Manifest, [switch]$Reinstall)
    $toolchain = Get-QPetSuiteToolchain $Manifest
    $uvVersion = (Invoke-QPetSuiteNative $Uv @('--version') | Out-String).Trim()
    if ($uvVersion -cnotmatch ('^uv ' + [regex]::Escape($toolchain.uv) + '(?:\s|$)')) {
        throw 'Python installation requires the pinned uv version and its reviewed download table.'
    }
    # uv's fixed release embeds the exact official Python URLs and SHA-256s
    # documented in the lock. Ignore caller metadata/mirror overrides for this
    # bootstrap, without changing persistent environment or configuration files.
    $overrides = @('UV_PYTHON_DOWNLOADS_JSON_URL', 'UV_PYTHON_INSTALL_MIRROR',
        'UV_COMPILE_BYTECODE', 'UV_CONFIG_FILE', 'UV_PYTHON_INSTALL_DIR')
    $saved = @{}
    foreach ($name in $overrides) {
        $saved[$name] = @{ present = (Test-Path -LiteralPath ('Env:' + $name)); value = [Environment]::GetEnvironmentVariable($name, 'Process') }
        [Environment]::SetEnvironmentVariable($name, [NullString]::Value, 'Process')
    }
    try {
        [Environment]::SetEnvironmentVariable('UV_PYTHON_INSTALL_DIR', (Join-Path $Root 'runtime/python'), 'Process')
        # Verify existing bytes before uv or Python can reuse or replace them.
        $identities = @{}
        foreach ($version in @($toolchain.astrbotPython, $toolchain.maibotPython)) {
            $identities[$version] = Initialize-QPetSuitePythonIdentity $Root $Uv $version $Manifest
        }
        $arguments = @('python', 'install', '--no-config', '--no-bin', '--no-registry')
        if ($Reinstall) { $arguments += '--reinstall' }
        Invoke-QPetSuiteNative $Uv ($arguments + @($toolchain.astrbotPython, $toolchain.maibotPython)) | Out-Host
        $pythonRoot = [IO.Path]::GetFullPath((Join-Path $Root 'runtime/python')).TrimEnd('\', '/')
        $paths = [ordered]@{}
        foreach ($id in @('astrbot', 'maibot')) {
            $version = (Get-QPetSuiteProperty $Manifest.components $id).python
            $layout = Get-QPetSuitePythonIdentityLayout $Root $version
            $record = $identities[$version]
            if (!$record) {
                # Only an absent-at-entry target reaches this clean-install path.
                $record = New-QPetSuitePythonIdentityRecord $layout.target $version $Manifest
            }
            [void](Assert-QPetSuitePythonIdentityRecord $layout.target $version $Manifest $record)
            $path = (Invoke-QPetSuiteNative $Uv @('python', 'find', '--no-config', '--system', $version) | Out-String).Trim()
            if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw ('The pinned Python ' + $version + ' runtime was not found.') }
            $path = [IO.Path]::GetFullPath($path)
            if (!$path.StartsWith($pythonRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
                throw 'Python discovery escaped the private suite runtime. No external interpreter was used.'
            }
            $relative = $path.Substring([IO.Path]::GetFullPath($Root).TrimEnd('\', '/').Length + 1)
            [void](Assert-QPetSuiteGeneratedPath $Root $relative -SkipChildren)
            if ($path -ine (Join-Path $layout.target 'python.exe')) {
                throw 'Python discovery did not select the completely verified pinned distribution.'
            }
            $actual = (Invoke-QPetSuiteNative $path @('-B', '--version') | Out-String).Trim()
            if ($actual -cne ('Python ' + $version)) { throw ('The managed Python version does not match the pinned ' + $version + '.') }
            [void](Assert-QPetSuitePythonIdentityRecord $layout.target $version $Manifest $record)
            Write-QPetSuiteJson $layout.receipt $record
            $paths[$id] = $path
        }
        return [pscustomobject]$paths
    } finally {
        foreach ($name in $overrides) {
            if ($saved[$name].present) { Set-Item -LiteralPath ('Env:' + $name) -Value $saved[$name].value }
            else { Remove-Item -LiteralPath ('Env:' + $name) -ErrorAction SilentlyContinue }
        }
    }
}

function Test-QPetSuitePort {
    param([int]$Port)
    $client = [Net.Sockets.TcpClient]::new()
    try {
        $task = $client.ConnectAsync('127.0.0.1', $Port)
        if (!$task.Wait(250)) { return $false }
        return $client.Connected
    } catch { return $false } finally { $client.Dispose() }
}

function Get-QPetSuitePorts {
    param([string]$Root)
    $ports = [ordered]@{ llbotWeb = 3080; onebot = 6700; astrbotWeb = 6185; astrbotWs = 6199; maibotWeb = 8001; qpetBridge = 17670; maiBridge = 17671 }
    $configuration = Read-QPetSuiteJson (Join-Path $Root 'state\configuration.json')
    $configured = Get-QPetSuiteProperty $configuration 'ports'
    foreach ($key in @($ports.Keys)) {
        $value = Get-QPetSuiteProperty $configured $key
        if ($null -ne $value) {
            $number = 0
            if (![int]::TryParse([string]$value, [ref]$number) -or $number -lt 1024 -or $number -gt 65535) { throw 'Invalid configured suite port.' }
            $ports[$key] = $number
        }
    }
    if (@($ports.Values | Select-Object -Unique).Count -ne $ports.Count) { throw 'Suite ports must not overlap.' }
    return [pscustomobject]$ports
}

function Get-QPetSuiteReservedPorts {
    param([ValidateSet('llbot', 'astrbot', 'maibot')][string]$Component, $Ports, $Installation)
    switch ($Component) {
        'llbot' { @($Ports.llbotWeb, $Ports.onebot) }
        'astrbot' { @($Ports.astrbotWeb, $Ports.astrbotWs) }
        'maibot' {
            $Ports.maibotWeb
            if ((Get-QPetSuiteProperty $Installation 'sourceMode') -eq 'Vendor') { $Ports.maiBridge }
        }
    }
    # qpetBridge belongs to the independently managed Q-PET panel, which is
    # expected to be listening before a cooperating MaiBot worker starts.
}

function Get-QPetSuitePowerShell {
    $executable = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    if (!(Test-Path -LiteralPath $executable -PathType Leaf)) { throw 'Windows PowerShell was not found.' }
    return $executable
}

function New-QPetSuiteLifetimeJob {
    Assert-QPetSuiteWindows
    if (!(('QPetSuiteLifetime' -as [type]))) {
        Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;
public sealed class QPetSuiteLifetime : IDisposable {
    [StructLayout(LayoutKind.Sequential)] struct Basic {
        public long PerProcessUserTimeLimit, PerJobUserTimeLimit;
        public uint LimitFlags;
        public UIntPtr MinimumWorkingSetSize, MaximumWorkingSetSize;
        public uint ActiveProcessLimit;
        public UIntPtr Affinity;
        public uint PriorityClass, SchedulingClass;
    }
    [StructLayout(LayoutKind.Sequential)] struct Counters {
        public ulong ReadOperationCount, WriteOperationCount, OtherOperationCount;
        public ulong ReadTransferCount, WriteTransferCount, OtherTransferCount;
    }
    [StructLayout(LayoutKind.Sequential)] struct Extended {
        public Basic BasicLimitInformation;
        public Counters IoInfo;
        public UIntPtr ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed;
    }
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)] static extern IntPtr CreateJobObject(IntPtr attributes, string name);
    [DllImport("kernel32.dll", SetLastError=true)] static extern bool SetInformationJobObject(IntPtr job, int kind, ref Extended value, uint length);
    [DllImport("kernel32.dll", SetLastError=true)] static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
    IntPtr handle;
    public QPetSuiteLifetime() {
        handle=CreateJobObject(IntPtr.Zero, null);
        if(handle==IntPtr.Zero) throw new Win32Exception();
        Extended info=new Extended(); info.BasicLimitInformation.LimitFlags=0x2000;
        if(!SetInformationJobObject(handle, 9, ref info, (uint)Marshal.SizeOf(typeof(Extended)))) {
            int error=Marshal.GetLastWin32Error(); CloseHandle(handle); handle=IntPtr.Zero; throw new Win32Exception(error);
        }
        using(Process current=Process.GetCurrentProcess()) {
            if(!AssignProcessToJobObject(handle,current.Handle)) {
                int error=Marshal.GetLastWin32Error(); CloseHandle(handle); handle=IntPtr.Zero; throw new Win32Exception(error);
            }
        }
    }
    public void Dispose() { if(handle!=IntPtr.Zero) { IntPtr old=handle; handle=IntPtr.Zero; CloseHandle(old); } }
}
'@
    }
    return New-Object QPetSuiteLifetime
}

function ConvertTo-QPetSuiteArgument {
    param([AllowEmptyString()][string]$Value)
    # Windows CommandLineToArgvW quoting, including trailing backslashes.
    return '"' + [regex]::Replace([regex]::Replace($Value, '(\\*)"', '$1$1\"'), '(\\+)$', '$1$1') + '"'
}

function Get-QPetSuiteProcessRecords {
    param([string]$Root)
    $value = Read-QPetSuiteJson (Join-Path $Root 'state\processes.json')
    $records = @{}
    if ($value -and (Get-QPetSuiteProperty $value 'schemaVersion') -eq 1) {
        foreach ($id in @('llbot', 'astrbot', 'maibot')) {
            $record = Get-QPetSuiteProperty (Get-QPetSuiteProperty $value 'components') $id
            if ($record) { $records[$id] = $record }
        }
    }
    return $records
}

function Test-QPetSuiteOwnedProcess {
    param([string]$Root, $Record)
    if (!$Record) { return $false }
    try {
        if ($Record.instanceId -notmatch '^[0-9a-f]{32}$' -or [int]$Record.pid -le 0) { return $false }
        $wrapper = Join-Path $Root 'control\tools\suite\Run-Component.ps1'
        if ($Record.wrapper -ine $wrapper -or $Record.executable -ine (Get-QPetSuitePowerShell)) { return $false }
        $process = Get-Process -Id ([int]$Record.pid) -ErrorAction Stop
        if ($process.Path -ine $Record.executable -or
            $process.StartTime.ToUniversalTime().Ticks.ToString() -cne [string]$Record.startTimeUtcTicks) { return $false }
        $native = Get-CimInstance Win32_Process -Filter ('ProcessId = ' + [int]$Record.pid) -ErrorAction Stop
        if (!$native.CommandLine -or $native.CommandLine.IndexOf($wrapper, [StringComparison]::OrdinalIgnoreCase) -lt 0 -or
            $native.CommandLine.IndexOf($Record.instanceId, [StringComparison]::Ordinal) -lt 0) { return $false }
        return $true
    } catch { return $false }
}

function Assert-QPetSuiteNoDetachedComponent {
    param([string]$Root, $Installation, [string[]]$Components)
    if (!$Installation -or !$Components -or $Components.Count -eq 0) { return }
    $processes = Get-CimInstance Win32_Process -ErrorAction Stop
    foreach ($id in $Components) {
        $entry = Get-QPetSuiteProperty $Installation.paths $id
        if (!$entry -or !$entry.StartsWith($Root.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) { continue }
        $toolDirectory = Join-Path $Root ('runtime\uv-tools\' + $id + '\')
        foreach ($process in $processes) {
            $command = [string]$process.CommandLine
            $executable = [string]$process.ExecutablePath
            if ($executable -ieq $entry -or ($command -and $command.IndexOf($entry, [StringComparison]::OrdinalIgnoreCase) -ge 0) -or
                ($executable -and $executable.StartsWith($toolDirectory, [StringComparison]::OrdinalIgnoreCase))) {
                throw "$id has a detached or manually started process (PID $($process.ProcessId)). Close that instance before using suite controls."
            }
        }
    }
}

function Get-QPetSuiteStatus {
    param([string]$Root)
    $installation = Read-QPetSuiteJson (Join-Path $Root 'state\install.json')
    $relocation = Get-QPetSuiteRelocation $Root $installation
    $ports = Get-QPetSuitePorts $Root
    $records = Get-QPetSuiteProcessRecords $Root
    $items = @()
    foreach ($id in @('llbot', 'astrbot', 'maibot')) {
        $path = Get-QPetSuiteProperty (Get-QPetSuiteProperty $installation 'paths') $id
        $installed = [bool]($path -and (Test-Path -LiteralPath $path -PathType Leaf))
        $running = $false
        if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) { $running = Test-QPetSuiteOwnedProcess $Root $records[$id] }
        $port = switch ($id) { 'llbot' { $ports.onebot }; 'astrbot' { $ports.astrbotWeb }; 'maibot' { $ports.maibotWeb } }
        $webPort = switch ($id) { 'llbot' { $ports.llbotWeb }; 'astrbot' { $ports.astrbotWeb }; 'maibot' { $ports.maibotWeb } }
        $listening = Test-QPetSuitePort $port
        $health = if ($relocation) { 'relocation-required' } elseif (!$running -and $listening) { 'unmanaged-listener' } elseif (!$installed) { 'not-installed' }
            elseif ($running -and $listening) { 'listening' } elseif ($running) { 'starting-or-setup' } else { 'stopped' }
        $message = switch ($health) {
            'relocation-required' { 'This folder was moved or copied. Run Install-QPetSuite.cmd here to repair its generated environments before starting.' }
            'not-installed' { 'Run the unified installer first.' }
            'listening' { 'Managed process and local port are available; QQ login/model replies still need their own verification.' }
            'starting-or-setup' { 'Process is running. Open its window to complete first-run setup or inspect its log.' }
            'unmanaged-listener' { 'The port is held by an unmanaged process. It will not be stopped by Q-PET.' }
            default { 'Stopped.' }
        }
        $items += [pscustomobject]@{ id = $id; label = switch ($id) { 'llbot' { 'LLBot' }; 'astrbot' { 'AstrBot' }; 'maibot' { 'MaiBot' } }
            installed = $installed; running = [bool]$running; port = $port; portListening = [bool]$listening
            executable = $path; sourceMode = (Get-QPetSuiteProperty $installation 'sourceMode' 'Release')
            buildId = (Get-QPetSuiteProperty (Get-QPetSuiteProperty $installation 'sourceBuild') 'buildId')
            health = $health; message = $message; url = ('http://127.0.0.1:' + $webPort + '/') }
    }
    $runtimes = @()
    foreach ($id in @('git', 'ffmpeg', 'ffprobe')) {
        $path = Get-QPetSuiteProperty (Get-QPetSuiteProperty $installation 'paths') $id
        $present = [bool](!$relocation -and $path -and (Test-Path -LiteralPath $path -PathType Leaf))
        $runtimes += [pscustomobject]@{ id = $id; installed = $present; executable = $path
            version = (Get-QPetSuiteProperty (Get-QPetSuiteProperty $installation 'runtimeVersions') $id '')
            health = $(if ($relocation) { 'relocation-required' } elseif ($present) { 'installed' } else { 'not-installed' }) }
    }
    return [pscustomobject]@{ schemaVersion = 1; root = $Root; installed = [bool]$installation; relocationRequired = [bool]$relocation
        qpetHome = (Get-QPetSuiteProperty $installation 'qpetHome'); sourceMode = (Get-QPetSuiteProperty $installation 'sourceMode' 'Release')
        sourceBuild = (Get-QPetSuiteProperty $installation 'sourceBuild')
        components = $items; runtimes = $runtimes; startup = (Get-QPetSuiteStartup $Root); checkedAt = [DateTime]::UtcNow.ToString('o') }
}

function Get-QPetSuiteStartup {
    param([string]$Root)
    $Root = Get-QPetSuiteAnchorRoot $Root
    if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
        return [pscustomobject]@{ available = $false; enabled = $false; status = 'Login startup requires Windows.' }
    }
    $controller = Join-Path $Root 'control\tools\Start-QPetSuite.ps1'
    if (!(Test-Path -LiteralPath $controller -PathType Leaf)) {
        return [pscustomobject]@{ available = $false; enabled = $false; status = 'Install the suite before enabling login startup.' }
    }
    $name = 'Q-PET Suite.lnk'
    $path = Join-Path ([Environment]::GetFolderPath('Startup')) $name
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) {
        return [pscustomobject]@{ available = $true; enabled = $false; status = 'Suite login startup disabled.' }
    }
    $arguments = (@('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $controller, '-Root', $Root) |
        ForEach-Object { ConvertTo-QPetSuiteArgument $_ }) -join ' '
    $shell = New-Object -ComObject WScript.Shell
    try {
        $link = $shell.CreateShortcut($path)
        try {
            if ($link.TargetPath -ine (Get-QPetSuitePowerShell) -or $link.Arguments -cne $arguments) {
                return [pscustomobject]@{ available = $false; enabled = $false; status = 'The startup shortcut belongs to a different installation.' }
            }
        } finally { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($link) }
    } finally { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($shell) }
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder')
    if ($key) {
        try {
            $flag = $key.GetValue($name)
            if ($flag -is [byte[]] -and $flag.Length -gt 0 -and $flag[0] -in @(3, 7)) {
                return [pscustomobject]@{ available = $true; enabled = $false; status = 'Windows disabled this startup item. Enable Q-PET Suite in Task Manager > Startup apps.' }
            }
        } finally { $key.Dispose() }
    }
    return [pscustomobject]@{ available = $true; enabled = $true; status = 'Suite login startup enabled.' }
}

function Assert-QPetSuiteInitialized {
    param([string]$Root)
    $failure = 'The suite configuration is incomplete. Rerun Install-QPetSuite.ps1 before starting components.'
    try {
        $private = Read-QPetSuiteJson (Join-Path $Root 'config\suite.json')
        $summary = Read-QPetSuiteJson (Join-Path $Root 'state\configuration.json')
    } catch {
        # Parsing a private configuration must never echo its contents to logs.
        throw $failure
    }
    if ((Get-QPetSuiteProperty $private 'schemaVersion') -ne 1 -or
        (Get-QPetSuiteProperty $summary 'schemaVersion') -ne 1) { throw $failure }
    # configured=false is the completed safe initial state: management pages may
    # run while QQ connections and model calls remain disabled by configure.py.
}

function Start-QPetSuiteManaged {
    param([string]$Root, [ValidateSet('All', 'llbot', 'astrbot', 'maibot')][string]$Component = 'All')
    Assert-QPetSuiteInitialized $Root
    Assert-QPetSuiteWindows
    $installation = Read-QPetSuiteJson (Join-Path $Root 'state\install.json')
    if (!$installation) { throw 'Run Install-QPetSuite.ps1 first.' }
    Assert-QPetSuiteInstallationLocation $Root $installation
    $wrapper = Join-Path $Root 'control\tools\suite\Run-Component.ps1'
    if (!(Test-Path -LiteralPath $wrapper -PathType Leaf)) { throw 'The installed suite controller is missing. Rerun the unified installer.' }
    $records = Get-QPetSuiteProcessRecords $Root
    $ports = Get-QPetSuitePorts $Root
    $ids = if ($Component -eq 'All') { @('llbot', 'astrbot', 'maibot') } else { @($Component) }
    $notRunning = @($ids | Where-Object { !(Test-QPetSuiteOwnedProcess $Root $records[$_]) })
    Assert-QPetSuiteNoDetachedComponent $Root $installation $notRunning
    foreach ($id in $ids) {
        if (Test-QPetSuiteOwnedProcess $Root $records[$id]) { continue }
        $executable = Get-QPetSuiteProperty $installation.paths $id
        if (!$executable -or !(Test-Path -LiteralPath $executable -PathType Leaf)) { throw "$id is not installed." }
        $reserved = @(Get-QPetSuiteReservedPorts $id $ports $installation)
        foreach ($port in $reserved) { if (Test-QPetSuitePort $port) { throw "Port $port is already in use by an unmanaged process. Close that instance before starting $id." } }
    }
    foreach ($id in $ids) {
        if (Test-QPetSuiteOwnedProcess $Root $records[$id]) { continue }
        $instanceId = [guid]::NewGuid().ToString('N')
        $powerShell = Get-QPetSuitePowerShell
        $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $wrapper, '-Root', $Root, '-Component', $id, '-InstanceId', $instanceId)
        $argumentLine = ($arguments | ForEach-Object { ConvertTo-QPetSuiteArgument $_ }) -join ' '
        $process = Start-Process -FilePath $powerShell -ArgumentList $argumentLine -WorkingDirectory $Root -WindowStyle Minimized -PassThru
        $record = [pscustomobject]@{ pid = $process.Id; executable = $powerShell; wrapper = $wrapper
            startTimeUtcTicks = $process.StartTime.ToUniversalTime().Ticks.ToString(); instanceId = $instanceId }
        $records[$id] = $record
        Write-QPetSuiteJson (Join-Path $Root 'state\processes.json') @{ schemaVersion = 1; components = $records }
    }
}

function Stop-QPetSuiteManaged {
    param([string]$Root, [ValidateSet('All', 'llbot', 'astrbot', 'maibot')][string]$Component = 'All')
    Assert-QPetSuiteWindows
    $records = Get-QPetSuiteProcessRecords $Root
    $ids = if ($Component -eq 'All') { @('maibot', 'astrbot', 'llbot') } else { @($Component) }
    foreach ($id in $ids) {
        if (!$records.ContainsKey($id)) { continue }
        $record = $records[$id]
        if (Test-QPetSuiteOwnedProcess $Root $record) {
            $ownedProcess = Get-Process -Id ([int]$record.pid) -ErrorAction Stop
            try {
                # Open and retain the process handle before checking creation time
                # again. Kill uses that handle rather than a potentially reused PID.
                $ownedHandle = $ownedProcess.Handle
                if ($ownedProcess.Path -ine $record.executable -or
                    $ownedProcess.StartTime.ToUniversalTime().Ticks.ToString() -cne [string]$record.startTimeUtcTicks) {
                    throw "The $id process identity changed before stopping; it was not stopped."
                }
                $ownedProcess.Kill()
                if (!$ownedProcess.WaitForExit(8000)) { throw "The managed $id process did not exit." }
                # Closing the wrapper's job handle also terminates its descendants.
            } finally { $ownedProcess.Dispose() }
        } else {
            $candidate = Get-Process -Id ([int]$record.pid) -ErrorAction SilentlyContinue
            if ($candidate -and $candidate.Path -ieq $record.executable -and
                $candidate.StartTime.ToUniversalTime().Ticks.ToString() -ceq [string]$record.startTimeUtcTicks) {
                throw "The $id process exists but its command identity could not be verified. It was not stopped."
            }
        }
        # A stale/reused PID is only a stale record. Never signal that process.
        $records.Remove($id)
        Write-QPetSuiteJson (Join-Path $Root 'state\processes.json') @{ schemaVersion = 1; components = $records }
    }
    $installation = Read-QPetSuiteJson (Join-Path $Root 'state\install.json')
    $ports = Get-QPetSuitePorts $Root
    $deadline = [DateTime]::UtcNow.AddSeconds(8)
    while ($true) {
        try {
            Assert-QPetSuiteNoDetachedComponent $Root $installation $ids
            foreach ($id in $ids) {
                $reserved = @(Get-QPetSuiteReservedPorts $id $ports $installation)
                foreach ($port in $reserved) {
                    if (Test-QPetSuitePort $port) { throw "Port $port is still held by an unmanaged process. No configuration should be overwritten until that instance is closed." }
                }
            }
            break
        }
        catch {
            if ([DateTime]::UtcNow -ge $deadline) { throw }
            Start-Sleep -Milliseconds 100
        }
    }
}

function Open-QPetSuiteDesktop {
    $base = if ([string]::IsNullOrWhiteSpace($env:Q_PET_HOME)) { Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Q-PET' } else { [IO.Path]::GetFullPath($env:Q_PET_HOME) }
    $desk = Join-Path $base 'desktop'
    $electron = Join-Path $desk 'node_modules\electron\dist\electron.exe'
    if ((Test-Path -LiteralPath $electron -PathType Leaf) -and (Test-Path -LiteralPath (Join-Path $desk 'runtime.json'))) {
        Start-Process -FilePath $electron -ArgumentList (ConvertTo-QPetSuiteArgument $desk) -WorkingDirectory $desk | Out-Null
    }
}

Export-ModuleMember -Function *-QPetSuite*
