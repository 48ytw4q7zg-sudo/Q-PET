$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$tokens = $null; $errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile((Join-Path $repo 'tools/upstream/local_runtime.ps1'), [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw 'The production update runtime must parse before its health checks are exercised.' }
$desktopFunction = $ast.Find({ param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Get-UpdateDesktop' }, $true)
. ([scriptblock]::Create($desktopFunction.Extent.Text))
$dispatch = $ast.Find({ param($node) $node -is [Management.Automation.Language.SwitchStatementAst] }, $true)
$clause = @($dispatch.Clauses | Where-Object { $_.Item1.Value -eq 'PanelStart' })
if ($clause.Count -ne 1) { throw 'The real panel-start operation must be unambiguous.' }
$body = $clause[0].Item2.Extent.Text
$panelStart = [scriptblock]::Create($body.Substring(1, $body.Length - 2))

# Execute the production operation with synthetic process/HTTP observations.
# No desktop, account profile, process control or network access is used.
$Root = Join-Path $repo 'fixture-suite'
$QPetHome = Join-Path $repo 'fixture-home'
$desktopPath = Join-Path $QPetHome 'desktop'
$electron = Join-Path $desktopPath 'node_modules/electron/dist/electron.exe'
$runtime = [pscustomobject]@{ dotnet = 'Invoke-FixturePanel'; assembly = 'fixture.dll' }
$Desktop = $true
function Assert-UpdatePanel { }
function Invoke-FixturePanel { $script:LASTEXITCODE = 0; 'http://127.0.0.1:50123/' }
function Invoke-RestMethod { [pscustomobject]@{ installed = $true; root = $Root } }
function Open-QPetSuiteDesktop { $script:opened = $true }
function Read-QPetSuiteJson { $script:stamp }
function Get-QPetSuiteProperty { param($Value, [string]$Name) $Value.$Name }
function Get-CimInstance { [pscustomobject]@{ CommandLine = 'electron "' + $desktopPath + '"' } }
function Get-Process {
    param([int]$Id)
    if ($Id -ne 50123 -or (!$script:opened -and !$script:retained)) { return $null }
    $started = if (!$script:opened) { $script:retainedStart } else { $script:currentStart }
    $process = [pscustomobject]@{ Id = 50123; Path = $(if ($script:foreign) { $electron + '.other' } else { $electron }); StartTime = $started }
    $process | Add-Member -MemberType ScriptMethod -Name Dispose -Value { }
    return $process
}
function Start-Sleep { throw 'fixture-health-not-ready' }

$failed = [Collections.Generic.List[string]]::new()
$count = 0
function Check-Desktop {
    param([string]$Name, $Stamp, [bool]$Expected, [switch]$Retained, [switch]$ReusedPid, [switch]$Foreign)
    $script:count++
    $script:stamp = $Stamp
    $script:opened = $false
    $script:retained = [bool]$Retained
    $script:foreign = [bool]$Foreign
    $script:retainedStart = [DateTime]::UtcNow.AddMinutes(-10)
    $script:currentStart = if ($Retained -and !$ReusedPid) { $script:retainedStart } else { [DateTime]::UtcNow.AddSeconds(-2) }
    $accepted = $false
    try { & $panelStart; $accepted = $true }
    catch { if ($_.Exception.Message -ne 'fixture-health-not-ready') { throw } }
    if ($accepted -ne $Expected) { $script:failed.Add($Name); Write-Host ('FAIL ' + $Name) }
}
function Stamp {
    param([string]$Renderer = 'sprite', [datetime]$At = [DateTime]::UtcNow, [int]$PidValue = 50123)
    [pscustomobject]@{ pid = $PidValue; renderer = $Renderer; at = $At.ToUniversalTime().ToString('O') }
}

Check-Desktop 'fresh sprite renderer' (Stamp) $true
Check-Desktop 'fresh Live2D renderer' (Stamp 'live2d') $true
Check-Desktop 'fresh loading renderer' (Stamp 'loading') $true
Check-Desktop 'a startup error stamp is not renderer readiness' ([pscustomobject]@{ pid = 50123; error = 'fixture'; at = [DateTime]::UtcNow.ToString('O') }) $false
Check-Desktop 'an invalid renderer is refused' (Stamp 'failed') $false
Check-Desktop 'a prior launch stamp is refused' (Stamp 'sprite' ([DateTime]::UtcNow.AddMinutes(-5))) $false
Check-Desktop 'a future stamp is refused' (Stamp 'sprite' ([DateTime]::UtcNow.AddMinutes(5))) $false
Check-Desktop 'an invalid timestamp is refused' ([pscustomobject]@{ pid = 50123; renderer = 'sprite'; at = 'not-a-time' }) $false
Check-Desktop 'an unrelated PID is refused' (Stamp 'sprite' ([DateTime]::UtcNow) 50124) $false
Check-Desktop 'an unrelated executable is refused' (Stamp) $false -Foreign
Check-Desktop 'recovery may retain an already healthy exact process' (Stamp 'sprite' ([DateTime]::UtcNow.AddMinutes(-9))) $true -Retained
Check-Desktop 'a reused PID cannot inherit the retained process stamp' (Stamp 'sprite' ([DateTime]::UtcNow.AddMinutes(-9))) $false -Retained -ReusedPid
if ($failed.Count) { throw ($failed.Count.ToString() + ' desktop readiness regressions failed: ' + ($failed -join '; ')) }
Write-Host ('Q-PET desktop readiness checks passed: ' + $count)
