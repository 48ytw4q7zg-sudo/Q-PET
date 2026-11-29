param(
    [string] $CompanionRoot = (Join-Path $PSScriptRoot '..\deploy\local')
)

$ErrorActionPreference = 'Stop'

$requiredDirectories = @(
    (Join-Path $CompanionRoot 'LLBot\LuckyLillia.exe'),
    (Join-Path $CompanionRoot 'AstrBot\.astrbot'),
    (Join-Path $CompanionRoot 'MaiBot\config'),
    (Join-Path $CompanionRoot 'Start-AstrBot.cmd'),
    (Join-Path $CompanionRoot 'Start-MaiBot.cmd')
)

$rows = foreach ($item in $requiredDirectories) {
    [pscustomobject]@{
        Path = $item
        Exists = Test-Path -LiteralPath $item
    }
}

$rows | Format-Table -AutoSize

"dotnet SDKs: $((dotnet --list-sdks) -join ', ')"
"node: $(node --version)"
"npm: $(npm.cmd --version)"
"python: $(python --version)"
"Python/SQLite: $(python -c "import sqlite3; print('OK')")"
"uv: $(uv --version)"
"git: $(git --version)"
"astrbot: $(astrbot --version 2>&1 | Select-Object -First 1)"
"maibot: $(maibot --version 2>&1 | Select-Object -First 1)"
"companion root: $([IO.Path]::GetFullPath($CompanionRoot))"

if ($rows | Where-Object { -not $_.Exists }) {
    Write-Host 'Companion deployment check FAILED. Install missing components first.'
    exit 1
}
Write-Host 'Companion deployment check PASSED. This does not verify QQ login or runtime connections.'
