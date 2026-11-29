param([string] $OpenQqDir = (Join-Path $env:USERPROFILE 'QPet-Deploy\OpenQQ'))

$ErrorActionPreference = 'Stop'

$configPath = Join-Path $OpenQqDir 'config\openqq.json'
$configExists = Test-Path -LiteralPath $configPath -PathType Leaf
$configPort = $null
if ($configExists) {
    $config = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
    $configPort = $config.ws.port
}

$web = Get-NetTCPConnection -LocalPort 17860 -State Listen -ErrorAction SilentlyContinue |
    Select-Object -First 1
$ws = Get-NetTCPConnection -LocalPort 6700 -State Listen -ErrorAction SilentlyContinue |
    Select-Object -First 1
$qq = Get-Process -Name QQ -ErrorAction SilentlyContinue |
    Select-Object -First 1

[pscustomobject]@{
    WebUiListening = [bool]$web
    WebUiOwnerPid = if ($web) { $web.OwningProcess } else { $null }
    ForwardWsListening = [bool]$ws
    ForwardWsOwnerPid = if ($ws) { $ws.OwningProcess } else { $null }
    SavedConfigExists = $configExists
    SavedConfigPort = $configPort
    QqProcessRunning = [bool]$qq
    QqProcessPid = if ($qq) { $qq.Id } else { $null }
} | Format-List

if (-not $configExists) {
    Write-Host 'Stage: setup wizard. Finish the wizard and click Start OpenQQ.'
} elseif (-not $ws) {
    Write-Host 'Stage: config saved, but forward WebSocket is not listening. Restart OpenQQ if needed.'
} else {
    Write-Host 'Stage: forward WebSocket is listening. Verify QQ session and Q-PET connection.'
}
