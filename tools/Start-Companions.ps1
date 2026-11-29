# Legacy manual deploy/local launcher. Integrated installs use Start-QPetSuite.cmd.
param(
    [string] $CompanionRoot = (Join-Path $PSScriptRoot '..\deploy\local'),
    [switch] $IncludeProxy
)

$ErrorActionPreference = 'Stop'

$astrCmd = Join-Path $CompanionRoot 'Start-AstrBot.cmd'
$maiCmd = Join-Path $CompanionRoot 'Start-MaiBot.cmd'
$llbotExe = Join-Path $CompanionRoot 'LLBot\LuckyLillia.exe'

foreach ($item in @($astrCmd, $maiCmd, $llbotExe)) {
    if (-not (Test-Path -LiteralPath $item -PathType Leaf)) {
        throw "找不到组件：$item"
    }
}

$running = Get-CimInstance Win32_Process | Where-Object {
    $_.ExecutablePath -eq $llbotExe
}
if (-not $running) {
    Start-Process -FilePath $llbotExe -WorkingDirectory (Split-Path -Parent $llbotExe) -WindowStyle Hidden
    Write-Host '已启动 LLBot Desktop。'
} else {
    Write-Host 'LLBot Desktop 已在运行，跳过。'
}

foreach ($cmd in @($astrCmd, $maiCmd)) {
    $name = Split-Path -Leaf $cmd
    $owners = Get-CimInstance Win32_Process | Where-Object {
        $_.CommandLine -like ('*' + $name + '*')
    }
    if (-not $owners) {
        Start-Process -FilePath $cmd -WorkingDirectory $CompanionRoot -WindowStyle Hidden
        Write-Host "已启动 $name。"
    } else {
        Write-Host "$name 已在运行，跳过。"
    }
}

if ($IncludeProxy) {
    $proxyExe = 'D:\AI\CLIProxyAPI\app\8.1.8\cli-proxy-api.exe'
    $proxyConfig = 'D:\AI\CLIProxyAPI\config.yaml'
    if ((Test-Path -LiteralPath $proxyExe -PathType Leaf) -and
        (Test-Path -LiteralPath $proxyConfig -PathType Leaf)) {
        $proxyRunning = Get-CimInstance Win32_Process | Where-Object {
            $_.ExecutablePath -eq $proxyExe
        }
        if (-not $proxyRunning) {
            Start-Process -FilePath $proxyExe -ArgumentList @('--config', ('"' + $proxyConfig + '"')) -WorkingDirectory 'D:\AI\CLIProxyAPI' -WindowStyle Hidden
            Write-Host '已启动 CLIProxyAPI。'
        } else {
            Write-Host 'CLIProxyAPI 已在运行，跳过。'
        }
    }
}
