$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$repository = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$tokens = $null; $errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile((Join-Path $repository 'tools/tests/suite-relocation.tests.ps1'), [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw 'The production relocation smoke must parse before testing its rename boundary.' }
$helper = $ast.Find({ param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Move-QPetRelocationDirectory' }, $true)
if ($helper) { . ([scriptblock]::Create($helper.Extent.Text)) }
$operations = @($ast.FindAll({ param($node)
    $node -is [Management.Automation.Language.CommandAst] -and
    $node.GetCommandName() -in @('Move-Item', 'Move-QPetRelocationDirectory')
}, $true))
if ($operations.Count -ne 2) { throw 'The smoke must have one forward and one restoring rename.' }
$moveOperation = [scriptblock]::Create($operations[0].Extent.Text)
function Invoke-FixtureMove([string]$Source, [string]$Destination) {
    $original = $Source; $moved = $Destination
    & $moveOperation
}
function Assert-Boundary([bool]$Condition, [string]$Message) {
    if (!$Condition) { throw $Message }
}
function Assert-BlockedMove([string]$Source, [string]$Destination, [string]$Sentinel) {
    $denied = $false
    try { Invoke-FixtureMove $Source $Destination } catch { $denied = $true }
    Assert-Boundary $denied 'The invalid rename was accepted.'
    Assert-Boundary ([IO.File]::Exists($Sentinel) -and [IO.File]::ReadAllText($Sentinel) -ceq 'preserve fixture bytes') 'Rejected relocation changed the source.'
}
function Remove-FixtureDirectoryLink([string]$Path, [string]$Sentinel) {
    Assert-Boundary (([IO.File]::GetAttributes($Path) -band [IO.FileAttributes]::ReparsePoint) -ne 0) 'Fixture cleanup requires the link itself.'
    # Bypass the Windows PowerShell 5.1 provider's junction-removal path.
    # Nonrecursive .NET deletion removes this link without walking its target.
    [IO.Directory]::Delete($Path, $false)
    Assert-Boundary ([IO.File]::Exists($Sentinel) -and [IO.File]::ReadAllText($Sentinel) -ceq 'preserve fixture bytes') 'Removing the fixture link changed its target.'
}
$root = Join-Path ([IO.Path]::GetTempPath()) ('qpet-relocation-boundary-' + [guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($root) | Out-Null
$failures = [Collections.Generic.List[string]]::new()
$count = 0
function Check-Rename([string]$Name, [scriptblock]$Action) {
    $script:count++
    $case = Join-Path $root ([guid]::NewGuid().ToString('N'))
    $source = Join-Path $case 'source folder'
    $destination = Join-Path $case 'new sibling folder'
    $sentinel = Join-Path $source 'nested/user.data'
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($sentinel)) | Out-Null
    [IO.File]::WriteAllText($sentinel, 'preserve fixture bytes')
    try { & $Action }
    catch { $script:failures.Add($Name); Write-Host ('FAIL ' + $Name + ': ' + $_.Exception.Message) }
}
try {
    Check-Rename 'a sibling rename preserves the complete tree and restores it' {
        $literalSource = Join-Path $case 'source folder [literal]'
        [IO.Directory]::Move($source, $literalSource)
        $source = $literalSource
        $sentinel = Join-Path $source 'nested/user.data'
        [IO.File]::SetAttributes($sentinel, [IO.FileAttributes]::ReadOnly)
        Invoke-FixtureMove $source $destination
        Assert-Boundary (![IO.Directory]::Exists($source)) 'The old directory remains after rename.'
        $after = Join-Path $destination 'nested/user.data'
        Assert-Boundary ([IO.File]::ReadAllText($after) -ceq 'preserve fixture bytes') 'Rename did not preserve file bytes.'
        Assert-Boundary (([IO.File]::GetAttributes($after) -band [IO.FileAttributes]::ReadOnly) -ne 0) 'Rename changed child attributes.'
        Invoke-FixtureMove $destination $source
        Assert-Boundary ([IO.File]::Exists($sentinel) -and ![IO.Directory]::Exists($destination)) 'Restoring the sibling failed.'
    }
    Check-Rename 'an existing target directory is never merged or overwritten' {
        [IO.Directory]::CreateDirectory($destination) | Out-Null
        [IO.File]::WriteAllText((Join-Path $destination 'unrelated.data'), 'keep target')
        Assert-BlockedMove $source $destination $sentinel
        Assert-Boundary ([IO.File]::ReadAllText((Join-Path $destination 'unrelated.data')) -ceq 'keep target') 'The destination was overwritten.'
    }
    Check-Rename 'an existing target file is never replaced' {
        [IO.File]::WriteAllText($destination, 'keep target')
        Assert-BlockedMove $source $destination $sentinel
        Assert-Boundary ([IO.File]::ReadAllText($destination) -ceq 'keep target') 'The target file was overwritten.'
    }
    Check-Rename 'a different parent is refused' {
        $other = Join-Path $case 'other parent'
        [IO.Directory]::CreateDirectory($other) | Out-Null
        Assert-BlockedMove $source (Join-Path $other 'moved') $sentinel
    }
    Check-Rename 'relative source and destination names are refused' {
        Push-Location -LiteralPath $case
        try { Assert-BlockedMove ([IO.Path]::GetFileName($source)) ([IO.Path]::GetFileName($destination)) $sentinel }
        finally { Pop-Location }
    }
    Check-Rename 'a file cannot be used as the directory source' {
        $file = Join-Path $case 'source.data'
        [IO.File]::WriteAllText($file, 'preserve fixture bytes')
        Assert-BlockedMove $file $destination $file
    }
    Check-Rename 'a linked source directory is refused' {
        $link = Join-Path $case 'linked-source'
        $kind = if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) { 'Junction' } else { 'SymbolicLink' }
        New-Item -ItemType $kind -Path $link -Target $source | Out-Null
        try { Assert-BlockedMove $link $destination $sentinel }
        finally { Remove-FixtureDirectoryLink $link $sentinel }
    }
    Check-Rename 'a linked ancestor cannot redirect a sibling rename' {
        $link = Join-Path $root ('linked-parent-' + [guid]::NewGuid().ToString('N'))
        $kind = if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) { 'Junction' } else { 'SymbolicLink' }
        New-Item -ItemType $kind -Path $link -Target $case | Out-Null
        try { Assert-BlockedMove (Join-Path $link ([IO.Path]::GetFileName($source))) (Join-Path $link 'moved') $sentinel }
        finally { Remove-FixtureDirectoryLink $link $sentinel }
    }
    if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) {
        Check-Rename 'a sharing violation preserves all original children without a recursive fallback' {
            [IO.File]::WriteAllText((Join-Path $source 'another.data'), 'keep unlocked sibling')
            $handle = [IO.File]::Open($sentinel, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
            try { Assert-BlockedMove $source $destination $sentinel }
            finally { $handle.Dispose() }
            Assert-Boundary ([IO.File]::ReadAllText((Join-Path $source 'another.data')) -ceq 'keep unlocked sibling') 'Sharing failure partially moved the source.'
            Assert-Boundary (!(Test-Path -LiteralPath $destination)) 'Sharing failure left a partial destination.'
        }
    }
    if ($failures.Count) { throw ($failures.Count.ToString() + ' relocation boundary regressions failed: ' + ($failures -join '; ')) }
    Write-Host ('Q-PET strict relocation boundary checks passed: ' + $count)
} finally {
    Remove-Item -LiteralPath $root -Recurse -Force
}
