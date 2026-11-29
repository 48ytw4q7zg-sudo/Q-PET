param(
    [string] $CompanionRoot = (Join-Path $PSScriptRoot '..\deploy\local'),
    [string] $ProxyExe,
    [string] $ProxyConfig
)

$ErrorActionPreference = 'Stop'

if (-not $ProxyExe) {
    $localProxyExe = 'D:\AI\CLIProxyAPI\app\8.1.8\cli-proxy-api.exe'
    $fallbackProxyExe = Join-Path $env:USERPROFILE 'QPet-Deploy\CLIProxyAPI\cli-proxy-api.exe'
    if (Test-Path -LiteralPath $localProxyExe -PathType Leaf) {
        $ProxyExe = $localProxyExe
    } else {
        $ProxyExe = $fallbackProxyExe
    }
}
if (-not $ProxyConfig) {
    $localProxyConfig = 'D:\AI\CLIProxyAPI\config.yaml'
    $fallbackProxyConfig = Join-Path $env:USERPROFILE 'QPet-Deploy\CLIProxyAPI\config.yaml'
    if (Test-Path -LiteralPath $localProxyConfig -PathType Leaf) {
        $ProxyConfig = $localProxyConfig
    } else {
        $ProxyConfig = $fallbackProxyConfig
    }
}

$startup = [Environment]::GetFolderPath('Startup')
$shell = New-Object -ComObject WScript.Shell

function New-StartupShortcut {
    param([string] $Name, [string] $Target, [string] $Arguments, [string] $WorkingDirectory)

    if (-not (Test-Path -LiteralPath $Target -PathType Leaf)) {
        Write-Host "跳过 $Name：找不到 $Target"
        return
    }
    $link = $shell.CreateShortcut((Join-Path $startup $Name))
    $link.TargetPath = $Target
    $link.Arguments = $Arguments
    $link.WorkingDirectory = $WorkingDirectory
    $link.Save()
    Write-Host "已创建或更新 $Name"
    Write-Host "  目标: $Target"
    if ($Arguments) { Write-Host "  参数: $Arguments" }
    Write-Host "  起始位置: $WorkingDirectory"
}

$astrCmd = Join-Path $CompanionRoot 'Start-AstrBot.cmd'
$maiCmd = Join-Path $CompanionRoot 'Start-MaiBot.cmd'

New-StartupShortcut -Name 'AstrBot.lnk' -Target $astrCmd -Arguments '' -WorkingDirectory $CompanionRoot
New-StartupShortcut -Name 'MaiBot.lnk' -Target $maiCmd -Arguments '' -WorkingDirectory $CompanionRoot
New-StartupShortcut -Name 'CLIProxyAPI.lnk' -Target $ProxyExe -Arguments ('--config "' + $ProxyConfig + '"') -WorkingDirectory ([IO.Path]::GetDirectoryName($ProxyConfig))
explorer.exe $startup
