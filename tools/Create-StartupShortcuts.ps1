$ErrorActionPreference='Stop'
param(
    [string] $OpenQqCmd,
    [string] $ProxyExe,
    [string] $ProxyConfig
)

$deployRoot = Join-Path $env:USERPROFILE 'QPet-Deploy'
if (-not $OpenQqCmd) {
    $OpenQqCmd = Join-Path $deployRoot 'OpenQQ\openqq.cmd'
}
if (-not $ProxyExe) {
    $localProxyExe = 'D:\AI\CLIProxyAPI\app\8.1.8\cli-proxy-api.exe'
    $deployProxyExe = Join-Path $deployRoot 'CLIProxyAPI\cli-proxy-api.exe'
    if (Test-Path -LiteralPath $localProxyExe) {
        $ProxyExe = $localProxyExe
    } else {
        $ProxyExe = $deployProxyExe
    }
}
if (-not $ProxyConfig) {
    $localProxyConfig = 'D:\AI\CLIProxyAPI\config.yaml'
    $deployProxyConfig = Join-Path $deployRoot 'CLIProxyAPI\config.yaml'
    if (Test-Path -LiteralPath $localProxyConfig) {
        $ProxyConfig = $localProxyConfig
    } else {
        $ProxyConfig = $deployProxyConfig
    }
}

$startup = [Environment]::GetFolderPath('Startup')
$shell = New-Object -ComObject WScript.Shell

function New-StartupShortcut {
    param([string] $Name, [string] $Target, [string] $Arguments)

    if (-not (Test-Path -LiteralPath $Target)) {
        Write-Host "跳过 $Name：找不到 $Target"
        return
    }
    $link = $shell.CreateShortcut((Join-Path $startup $Name))
    $link.TargetPath = $Target
    $link.Arguments = $Arguments
    $link.WorkingDirectory = [IO.Path]::GetDirectoryName($Target)
    $link.Save()
    Write-Host "已创建 $Name"
    Write-Host "  目标: $Target"
    if ($Arguments) {
        Write-Host "  参数: $Arguments"
    }
}

New-StartupShortcut -Name 'OpenQQ.lnk' -Target $OpenQqCmd -Arguments ''
New-StartupShortcut -Name 'CLIProxyAPI.lnk' -Target $ProxyExe -Arguments ('--config "' + $ProxyConfig + '"')
explorer.exe $startup
