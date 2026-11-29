[CmdletBinding()]
param([string]$Dotnet = 'dotnet', [string]$Python = 'python', [switch]$SkipPython)
$ErrorActionPreference = 'Stop'
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
$env:POWERSHELL_TELEMETRY_OPTOUT = '1'
Push-Location $repo
try {
    # Real production classes talk to isolated loopback HTTP/WebSocket peers.
    # These checks never read a running suite configuration, log in, or send QQ.
    & $Dotnet run --project panel/tests/CoreChecks/CoreChecks.csproj -c Release --no-launch-profile
    if ($LASTEXITCODE -ne 0) { throw 'Core and cooperative protocol verification failed.' }
    if (!$SkipPython) {
        & $Python -m unittest discover -s integrations/tests -p 'test_*.py' -v
        if ($LASTEXITCODE -ne 0) { throw 'Bridge plugin checks failed. Use Python with the pinned maibot-plugin-sdk and aiohttp installed.' }
    }
    Write-Output 'Cooperation protocol verification passed. Real QQ login and provider access are separate user acceptance checks.'
} finally { Pop-Location }
