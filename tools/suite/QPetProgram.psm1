Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Get-QPetProgramField($Object, [string]$Name) {
    if ($null -eq $Object) { return $null }
    $property = $Object.PSObject.Properties[$Name]
    if ($property) { return $property.Value }
    return $null
}

function Assert-QPetProgramPlain([string]$Path) {
    $cursor = [IO.Path]::GetFullPath($Path)
    while ($cursor) {
        $entry = Get-Item -LiteralPath $cursor -Force -ErrorAction SilentlyContinue
        if ($entry -and ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Program paths must not contain file links.' }
        $parent = Split-Path -Parent $cursor
        if ($parent -eq $cursor) { break }
        $cursor = $parent
    }
}

function Read-QPetProgramJson([string]$Path) {
    Assert-QPetProgramPlain $Path
    if (!(Test-Path -LiteralPath $Path -PathType Leaf)) { return $null }
    if ((Get-Item -LiteralPath $Path).Length -gt 4MB) { throw 'Program metadata exceeds its size limit.' }
    $value = [IO.File]::ReadAllText($Path) | ConvertFrom-Json
    if ($null -eq $value -or $value -is [array] -or $value -is [string]) { throw 'Program metadata must be an object.' }
    return $value
}

function ConvertTo-QPetProgramAbsolute($Value) {
    if ($Value -isnot [string] -or [string]::IsNullOrWhiteSpace($Value) -or
        ![IO.Path]::IsPathRooted($Value) -or $Value -match '[\x00\r\n]') { throw 'Program binding must use absolute local paths.' }
    return [IO.Path]::GetFullPath($Value).TrimEnd('\', '/')
}

function ConvertTo-QPetProgramRelative([string]$Root, [string]$Name) {
    if ($Name.Length -lt 1 -or $Name.Length -gt 1024 -or $Name -match '[\\:\x00\r\n]' -or
        @($Name.Split('/') | Where-Object { !$_ -or $_ -in @('.', '..') -or $_.EndsWith(' ') -or $_.EndsWith('.') }).Count) {
        throw 'Invalid program inventory path.'
    }
    $path = [IO.Path]::GetFullPath((Join-Path $Root $Name))
    if (!$path.StartsWith($Root + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) { throw 'Program inventory escaped its root.' }
    Assert-QPetProgramPlain $path
    return $path
}

function Get-QPetProgramFiles([string]$Root) {
    Assert-QPetProgramPlain $Root
    $directories = [Collections.Generic.Stack[string]]::new()
    $directories.Push($Root)
    while ($directories.Count) {
        foreach ($entry in Get-ChildItem -LiteralPath $directories.Pop() -Force) {
            if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Program files must not contain file links.' }
            if ($entry.PSIsContainer) { $directories.Push($entry.FullName) } else { $entry }
        }
    }
}

function Get-QPetProgram {
    [CmdletBinding()]
    param([string]$Root, [Parameter(Mandatory=$true)][string]$QPetHome, [switch]$MetadataOnly)
    $homePath = ConvertTo-QPetProgramAbsolute $QPetHome
    Assert-QPetProgramPlain $homePath
    $installation = $null; $manifest = $null
    if ($Root) {
        $Root = ConvertTo-QPetProgramAbsolute $Root
        $installation = Read-QPetProgramJson (Join-Path $Root 'state/install.json')
        if (!$installation -or (Get-QPetProgramField $installation 'schemaVersion') -ne 1 -or
            (ConvertTo-QPetProgramAbsolute (Get-QPetProgramField $installation 'root')) -ine $Root -or
            (ConvertTo-QPetProgramAbsolute (Get-QPetProgramField $installation 'qpetHome')) -ine $homePath -or
            (Test-Path -LiteralPath (Join-Path $Root 'state/relocation-pending.json'))) { throw 'Program installation ownership is invalid.' }
        $manifest = Read-QPetProgramJson (Join-Path $Root 'state/qpet-program.json')
    }
    if (!$manifest) {
        $anchor = Get-QPetProgramField $installation 'localUpdateRoot'
        if ($anchor -and (ConvertTo-QPetProgramAbsolute $anchor) -ine $Root) { throw 'A candidate generation must contain its program manifest.' }
        $desktop = Join-Path $homePath 'desktop'
        $runtime = Read-QPetProgramJson (Join-Path $desktop 'runtime.json')
        if (!$runtime) { throw 'The retained Q-PET desktop runtime is missing.' }
        $assembly = ConvertTo-QPetProgramAbsolute (Get-QPetProgramField $runtime 'assembly')
        $dotnet = ConvertTo-QPetProgramAbsolute (Get-QPetProgramField $runtime 'dotnet')
        $boundHome = Get-QPetProgramField $runtime 'qpetHome'
        if (!$assembly.StartsWith((Join-Path $homePath 'builds') + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase) -or
            [IO.Path]::GetFileName($assembly) -cne 'QPet.Panel.dll' -or [IO.Path]::GetFileName($dotnet) -ine 'dotnet.exe' -or
            !(Test-Path -LiteralPath $assembly -PathType Leaf) -or !(Test-Path -LiteralPath $dotnet -PathType Leaf) -or
            ($boundHome -and (ConvertTo-QPetProgramAbsolute $boundHome) -ine $homePath)) { throw 'The retained Q-PET program binding is invalid.' }
        Assert-QPetProgramPlain $assembly; Assert-QPetProgramPlain $dotnet
        return [pscustomobject]@{ root=$Root; qpetHome=$homePath; programRoot=$homePath; assembly=$assembly; desktop=$desktop
            dotnet=$dotnet; electron=(Join-Path $desktop 'node_modules/electron/dist/electron.exe'); sourceCommit=''; legacy=$true }
    }
    $program = Join-Path $Root 'apps/qpet'
    $commit = Get-QPetProgramField $manifest 'sourceCommit'
    if ((Get-QPetProgramField $manifest 'schemaVersion') -ne 1 -or $commit -cnotmatch '^[a-f0-9]{40}$' -or
        $commit -cne (Get-QPetProgramField $installation 'repositoryCommit') -or
        (ConvertTo-QPetProgramAbsolute (Get-QPetProgramField $manifest 'root')) -ine $Root -or
        (ConvertTo-QPetProgramAbsolute (Get-QPetProgramField $manifest 'qpetHome')) -ine $homePath -or
        (ConvertTo-QPetProgramAbsolute (Get-QPetProgramField $manifest 'programRoot')) -ine $program -or
        (Get-QPetProgramField $manifest 'assembly') -cne 'panel/QPet.Panel.dll' -or
        (Get-QPetProgramField $manifest 'desktop') -cne 'desktop') { throw 'Candidate program identity is invalid.' }
    $dotnet = ConvertTo-QPetProgramAbsolute (Get-QPetProgramField $manifest 'dotnet')
    $dotnetHash = Get-QPetProgramField $manifest 'dotnetSha256'
    if (!$dotnet.StartsWith((Join-Path $Root 'runtime') + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase) -or
        [IO.Path]::GetFileName($dotnet) -ine 'dotnet.exe' -or !(Test-Path -LiteralPath $dotnet -PathType Leaf) -or
        $dotnetHash -cnotmatch '^[a-f0-9]{64}$') { throw 'Candidate .NET host escaped the private runtime.' }
    Assert-QPetProgramPlain $dotnet
    $files = Get-QPetProgramField $manifest 'files'
    $entries = @($files.PSObject.Properties)
    if ($entries.Count -lt 10 -or $entries.Count -gt 25000) { throw 'Candidate program inventory is incomplete.' }
    $seen = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    foreach ($entry in $entries) {
        if (!$seen.Add($entry.Name) -or $entry.Value -isnot [string] -or $entry.Value -cnotmatch '^[a-f0-9]{64}$') { throw 'Candidate program inventory is invalid.' }
        $file = ConvertTo-QPetProgramRelative $program $entry.Name
        if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw 'A candidate program file is missing.' }
        if (!$MetadataOnly -and (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant() -cne $entry.Value) { throw 'A candidate program file changed after verification.' }
    }
    foreach ($required in @('panel/QPet.Panel.dll','panel/QPet.Panel.deps.json','panel/QPet.Panel.runtimeconfig.json',
        'desktop/package.json','desktop/main.cjs','desktop/program-generation.cjs','desktop/preload.cjs','desktop/window-geometry.cjs',
        'desktop/runtime.json','desktop/node_modules/electron/dist/electron.exe')) {
        if (!$seen.Contains($required)) { throw 'A required candidate program entry is not in its inventory.' }
    }
    if (!$MetadataOnly) {
        if ((Get-FileHash -LiteralPath $dotnet -Algorithm SHA256).Hash.ToLowerInvariant() -cne $dotnetHash) { throw 'The candidate .NET host changed after verification.' }
        $actual = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
        foreach ($file in Get-QPetProgramFiles $program) { [void]$actual.Add($file.FullName.Substring($program.Length + 1).Replace('\','/')) }
        if (!$seen.SetEquals($actual)) { throw 'Candidate program contains unverified extra files.' }
    }
    $desktop = Join-Path $program 'desktop'; $assembly = Join-Path $program 'panel/QPet.Panel.dll'
    $runtime = Read-QPetProgramJson (Join-Path $desktop 'runtime.json')
    if (!$runtime -or (ConvertTo-QPetProgramAbsolute (Get-QPetProgramField $runtime 'assembly')) -ine $assembly -or
        (ConvertTo-QPetProgramAbsolute (Get-QPetProgramField $runtime 'dotnet')) -ine $dotnet -or
        (ConvertTo-QPetProgramAbsolute (Get-QPetProgramField $runtime 'qpetHome')) -ine $homePath -or
        (ConvertTo-QPetProgramAbsolute (Get-QPetProgramField $runtime 'qpetProgramManifest')) -ine (Join-Path $Root 'state/qpet-program.json')) {
        throw 'Candidate desktop does not bind the verified program and personal home.'
    }
    return [pscustomobject]@{ root=$Root; qpetHome=$homePath; programRoot=$program; assembly=$assembly; desktop=$desktop; dotnet=$dotnet
        electron=(Join-Path $desktop 'node_modules/electron/dist/electron.exe'); sourceCommit=$commit; legacy=$false }
}

function Publish-QPetProgramPanel {
    param([string]$Dotnet, [string]$Source, [string]$Destination)
    # Candidate SDKs have their own compiler-server identity. Leaving one alive
    # can hold the entire retained checkout open after activation or rollback.
    # Scope this policy to this publish; never terminate unrelated SDK processes.
    & $Dotnet publish (Join-Path $Source 'panel/QPet.Panel.csproj') -c Release `
        --disable-build-servers -p:UseSharedCompilation=false `
        --no-self-contained -p:UseAppHost=false -o $Destination --nologo -v quiet
    if ($LASTEXITCODE -ne 0) { throw 'Candidate panel build failed.' }
}

function Move-QPetProgramDirectory {
    param([string]$Source, [string]$Destination)
    $sourcePath = ConvertTo-QPetProgramAbsolute $Source
    $targetPath = ConvertTo-QPetProgramAbsolute $Destination
    $comparison = if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) {
        [StringComparison]::OrdinalIgnoreCase
    } else { [StringComparison]::Ordinal }
    # The CI relocation deliberately chooses a new sibling name. Requiring the
    # identical parent keeps both sides on one volume and excludes copy/merge
    # semantics, including Move-Item's fallback after a failed Windows rename.
    if (![string]::Equals([IO.Path]::GetDirectoryName($sourcePath), [IO.Path]::GetDirectoryName($targetPath), $comparison) -or
        !(Test-Path -LiteralPath $sourcePath -PathType Container) -or
        (Get-Item -LiteralPath $targetPath -Force -ErrorAction SilentlyContinue)) {
        throw 'Relocation requires an existing source and an absent sibling destination on the same volume.'
    }
    Assert-QPetProgramPlain $sourcePath
    Assert-QPetProgramPlain ([IO.Path]::GetDirectoryName($targetPath))
    # A real sharing violation remains fatal. Never recurse, clear attributes,
    # overwrite another directory, or hide a partially completed move.
    [IO.Directory]::Move($sourcePath, $targetPath)
}

Export-ModuleMember -Function *-QPetProgram*
