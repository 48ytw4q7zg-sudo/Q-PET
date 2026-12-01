# This file is dot-sourced by QPetSuite.psm1. Receipts describe a private,
# generated interpreter distribution, never a plugin or user-data directory.
# A local receipt detects later changes; it is not a third-party signature.

function Get-QPetSuitePythonIdentityLayout {
    param([string]$Root, [string]$Version)
    if ($Version -notmatch '^3\.[0-9]+\.[0-9]+$') { throw 'A Python identity requires an exact version.' }
    $name = 'cpython-' + $Version + '-windows-x86_64-none'
    return [pscustomobject]@{
        name = $name
        target = Assert-QPetSuiteGeneratedPath $Root ('runtime/python/' + $name)
        receipt = Assert-QPetSuiteGeneratedPath $Root ('state/python-identities/' + $name + '.json') -SkipChildren
    }
}

function Get-QPetSuitePythonIdentityPin {
    param([string]$Version, $Manifest)
    $runtime = Get-QPetSuiteProperty $Manifest.dependencies.python.runtimes $Version
    if (!$runtime -or $runtime.sha256 -notmatch '^[0-9a-f]{64}$' -or
        $Manifest.bootstrap.uv.artifact.sha256 -notmatch '^[0-9a-f]{64}$') {
        throw 'Missing Python or uv archive identity in the pinned toolchain.'
    }
    return [pscustomobject][ordered]@{
        provider = 'uv-managed-cpython'
        platform = 'windows-x64'
        pythonVersion = $Version
        build = $runtime.build
        archiveUrl = $runtime.url
        archiveSha256 = $runtime.sha256
        uvVersion = $Manifest.bootstrap.uv.version
        uvArchiveSha256 = $Manifest.bootstrap.uv.artifact.sha256
        metadataUrl = $Manifest.dependencies.python.metadataUrl
    }
}

function Get-QPetSuitePythonTreeIdentity {
    param([string]$Directory)
    $base = [IO.Path]::GetFullPath($Directory).TrimEnd('\', '/')
    $rootItem = Get-Item -LiteralPath $base -Force -ErrorAction Stop
    if (!$rootItem.PSIsContainer -or ($rootItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'A Python identity root must be a real directory, not a link.'
    }
    $entries = [Collections.Generic.Dictionary[string,object]]::new([StringComparer]::Ordinal)
    $caseNames = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    $directories = [Collections.Generic.Stack[string]]::new()
    $directories.Push($base)
    while ($directories.Count -gt 0) {
        foreach ($path in [IO.Directory]::EnumerateFileSystemEntries($directories.Pop())) {
            $relative = $path.Substring($base.Length + 1).Replace('\', '/')
            if ($relative -match '[\x00-\x1f\x7f]|(^|/)\.\.(/|$)|[:\\]' -or !$caseNames.Add($relative)) {
                throw 'A Python identity contains an unsafe or ambiguous relative path.'
            }
            $item = Get-Item -LiteralPath $path -Force -ErrorAction Stop
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw ('Python cache identity rejects links: ' + $relative)
            }
            if ($item.PSIsContainer) {
                $entries.Add($relative, [pscustomobject][ordered]@{ type = 'directory'; size = 0; sha256 = '' })
                $directories.Push($path)
            } else {
                if ($item -isnot [IO.FileInfo]) { throw ('Unsupported Python cache entry: ' + $relative) }
                $before = $item.Length
                $hash = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
                $item.Refresh()
                if ($item.Length -ne $before -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                    throw ('Python cache changed while hashing: ' + $relative)
                }
                $entries.Add($relative, [pscustomobject][ordered]@{ type = 'file'; size = $before; sha256 = $hash })
            }
        }
    }
    $names = [string[]]@($entries.Keys)
    [Array]::Sort($names, [StringComparer]::Ordinal)
    $files = [ordered]@{}
    $canonical = [Text.StringBuilder]::new()
    $fileCount = 0
    foreach ($name in $names) {
        $entry = $entries[$name]
        $files[$name] = $entry
        [void]$canonical.Append($entry.type).Append("`t").Append($entry.size.ToString([Globalization.CultureInfo]::InvariantCulture)).Append("`t").Append($entry.sha256).Append("`t").Append($name).Append("`n")
        if ($entry.type -ceq 'file') { $fileCount++ }
    }
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $fingerprint = [BitConverter]::ToString($sha.ComputeHash($script:Utf8.GetBytes($canonical.ToString()))).Replace('-', '').ToLowerInvariant() }
    finally { $sha.Dispose() }
    return [pscustomobject]@{ fingerprint = $fingerprint; fileCount = $fileCount; entries = [pscustomobject]$files }
}

function New-QPetSuitePythonIdentityRecord {
    param([string]$Directory, [string]$Version, $Manifest)
    if (!(Test-Path -LiteralPath (Join-Path $Directory 'python.exe') -PathType Leaf)) {
        throw 'The clean pinned Python distribution is missing python.exe.'
    }
    $tree = Get-QPetSuitePythonTreeIdentity $Directory
    return [pscustomobject][ordered]@{
        schemaVersion = 1
        provenance = 'clean-install-by-pinned-uv'
        pin = Get-QPetSuitePythonIdentityPin $Version $Manifest
        fingerprint = $tree.fingerprint
        fileCount = $tree.fileCount
        entries = $tree.entries
    }
}

function Assert-QPetSuitePythonIdentityRecord {
    param([string]$Directory, [string]$Version, $Manifest, $Record)
    if (!$Record -or (Get-QPetSuiteProperty $Record 'schemaVersion') -ne 1 -or
        (Get-QPetSuiteProperty $Record 'provenance') -cne 'clean-install-by-pinned-uv') {
        throw 'Python cache identity receipt is missing or unsupported. Preserve this cache and explicitly rebuild it.'
    }
    $expectedPin = Get-QPetSuitePythonIdentityPin $Version $Manifest
    $actualPin = Get-QPetSuiteProperty $Record 'pin'
    foreach ($property in $expectedPin.PSObject.Properties) {
        if ((Get-QPetSuiteProperty $actualPin $property.Name) -cne $property.Value) {
            throw ('Python cache identity no longer matches the pinned toolchain: ' + $property.Name)
        }
    }
    $actual = Get-QPetSuitePythonTreeIdentity $Directory
    $recordEntries = Get-QPetSuiteProperty $Record 'entries'
    $recordNames = @($recordEntries.PSObject.Properties.Name)
    $actualNames = @($actual.entries.PSObject.Properties.Name)
    $unexpected = @($actualNames | Where-Object { $_ -cnotin $recordNames })
    if (!$recordEntries -or $recordNames.Count -ne $actualNames.Count -or
        $unexpected.Count -gt 0) {
        # Report only validated generated-tree paths, never private data or an
        # unchecked path supplied by a damaged receipt.
        $detail = if ($unexpected.Count) { ' First unexpected entry: ' + $unexpected[0] + '.' } else { '' }
        throw ('Python cache identity file set changed for ' + $Version + ' (expected ' +
            $recordNames.Count + ', actual ' + $actualNames.Count + ' entries).' + $detail +
            ' Preserve it and explicitly rebuild the managed cache.')
    }
    foreach ($name in $actualNames) {
        $expected = Get-QPetSuiteProperty $recordEntries $name
        $observed = Get-QPetSuiteProperty $actual.entries $name
        if ((Get-QPetSuiteProperty $expected 'type') -cne $observed.type -or
            (Get-QPetSuiteProperty $expected 'size') -ne $observed.size -or
            (Get-QPetSuiteProperty $expected 'sha256') -cne $observed.sha256) {
            throw ('Python cache identity changed: ' + $name + '. The cache and user data were not overwritten.')
        }
    }
    if ((Get-QPetSuiteProperty $Record 'fingerprint') -cne $actual.fingerprint -or
        (Get-QPetSuiteProperty $Record 'fileCount') -ne $actual.fileCount) {
        throw 'Python cache identity receipt fingerprint is inconsistent.'
    }
    return $actual
}

function Initialize-QPetSuitePythonIdentity {
    param([string]$Root, [string]$Uv, [string]$Version, $Manifest)
    $layout = Get-QPetSuitePythonIdentityLayout $Root $Version
    $record = Read-QPetSuiteJson $layout.receipt -MaxBytes 16MB
    if ($record) {
        [void](Assert-QPetSuitePythonIdentityRecord $layout.target $Version $Manifest $record)
        return $record
    }
    if (!(Test-Path -LiteralPath $layout.target)) { return $null }
    # A pre-receipt cache must never vouch for itself. Install an independent
    # copy with fixed uv metadata, then compare every entry without executing
    # the existing interpreter or replacing any existing bytes.
    $stage = Assert-QPetSuiteGeneratedPath $Root ('cache/python-identity-' + [guid]::NewGuid().ToString('N'))
    try {
        Invoke-QPetSuiteNative $Uv @('python', 'install', '--install-dir', $stage,
            '--no-config', '--no-bin', '--no-registry', '--no-cache', $Version) | Out-Host
        $clean = Assert-QPetSuiteGeneratedPath $Root ('cache/' + (Split-Path -Leaf $stage) + '/' + $layout.name)
        $record = New-QPetSuitePythonIdentityRecord $clean $Version $Manifest
        [void](Assert-QPetSuitePythonIdentityRecord $layout.target $Version $Manifest $record)
        Write-QPetSuiteJson $layout.receipt $record
        return $record
    } finally {
        if (Test-Path -LiteralPath $stage -PathType Container) {
            # uv may create a minor-version directory alias. Remove the link
            # itself before recursive cleanup; never visit its target.
            foreach ($entry in @(Get-ChildItem -LiteralPath $stage -Force)) {
                if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                    if ($entry.PSIsContainer -and [Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) { [IO.Directory]::Delete($entry.FullName, $false) }
                    else { [IO.File]::Delete($entry.FullName) }
                }
            }
            [void](Assert-QPetSuiteGeneratedPath $Root ('cache/' + (Split-Path -Leaf $stage)))
            Remove-Item -LiteralPath $stage -Recurse -Force
        }
    }
}

function Get-QPetSuitePythonIdentityProof {
    param([string]$Root, $Manifest)
    $proof = [ordered]@{}
    foreach ($id in @('astrbot', 'maibot')) {
        $version = (Get-QPetSuiteProperty $Manifest.components $id).python
        $layout = Get-QPetSuitePythonIdentityLayout $Root $version
        $record = Read-QPetSuiteJson $layout.receipt -MaxBytes 16MB
        $tree = Assert-QPetSuitePythonIdentityRecord $layout.target $version $Manifest $record
        $proof[$id] = [pscustomobject]@{ pin = $record.pin; fingerprint = $tree.fingerprint; fileCount = $tree.fileCount
            receipt = 'state/python-identities/' + $layout.name + '.json' }
    }
    return [pscustomobject]@{ schemaVersion = 1; runtimes = [pscustomobject]$proof }
}
