# Legacy manual deploy/local diagnostics. Integrated installs use Get-QPetSuiteStatus.ps1.
param(
    [string] $CompanionRoot = (Join-Path $PSScriptRoot '..\deploy\local')
)

$ErrorActionPreference = 'Stop'

$ports = @(3080, 6185, 6199, 6700, 8001, 8317)
$rows = foreach ($port in $ports) {
    $listeners = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
    [pscustomobject]@{
        Port = $port
        Listening = [bool]$listeners.Count
        OwnerPids = (($listeners | Select-Object -ExpandProperty OwningProcess -Unique) -join ',')
    }
}
$rows | Format-Table -AutoSize

$llbotExe = Join-Path $CompanionRoot 'LLBot\LuckyLillia.exe'
[pscustomobject]@{
    LLBotExe = Test-Path -LiteralPath $llbotExe -PathType Leaf
    QqProcessRunning = [bool](Get-Process -Name QQ -ErrorAction SilentlyContinue)
    AstrBotTool = [bool](Get-Command astrbot -ErrorAction SilentlyContinue)
    MaiBotTool = [bool](Get-Command maibot -ErrorAction SilentlyContinue)
} | Format-List
