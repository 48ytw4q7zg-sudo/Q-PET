[CmdletBinding()]
param([string]$Assembly = (Join-Path $PSScriptRoot '..\panel\bin\Release\net10.0-windows\QPet.Panel.dll'))
$ErrorActionPreference = 'Stop'
$dotnet = (Get-Command dotnet -ErrorAction Stop).Source
$tests = @(
  @{ method = 'GET'; path = '/bridge/v1/pet/state'; expected = 200 },
  @{ method = 'POST'; path = '/bridge/v1/handshake'; body = @{ protocol = 'qpet-cooperation-v1' }; expected = 200 },
  @{ method = 'POST'; path = '/bridge/v1/handshake'; body = @{ protocol = 'wrong' }; expected = 400 },
  @{ method = 'POST'; path = '/bridge/v1/streams/bind'; body = @{ scope = @{ kind = 'group'; id = '1001'; botQQ = '2002' } }; expected = 200 },
  @{ method = 'POST'; path = '/bridge/v1/streams/bind'; body = @{ scope = @{ kind = 'channel'; id = 'x' } }; expected = 400 },
  @{ method = 'POST'; path = '/bridge/v1/deliveries'; body = @{ taskId = 'task-1'; status = 'generated' }; expected = 200 },
  @{ method = 'GET'; path = '/bridge/v1/deliveries/task-1'; expected = 200 }
)
$assemblyPath = (Resolve-Path -LiteralPath $Assembly).Path
$assemblyDir = Split-Path -Parent $assemblyPath
$runDir = Join-Path ([IO.Path]::GetTempPath()) ('qpet-coop-run-' + [guid]::NewGuid().ToString('N'))
$profile = Join-Path $runDir 'profile'
$suite = Join-Path $runDir 'suite'
[void][IO.Directory]::CreateDirectory($profile)
[void][IO.Directory]::CreateDirectory((Join-Path $suite 'config'))
foreach ($name in @('persona', 'www')) {
  $source = Join-Path $assemblyDir $name
  if (Test-Path -LiteralPath $source -PathType Container) { Copy-Item -Path $source -Destination $profile -Recurse -Force }
}
$env:Q_PET_DATA_DIR = $profile
$env:Q_PET_SUITE_ROOT = $suite
$env:Q_PET_SESSIONS_DIR = (Join-Path $runDir 'sessions')
$env:Q_PET_HOME = (Join-Path $runDir 'home')
[void][IO.Directory]::CreateDirectory($env:Q_PET_HOME)
$listener = $null
try {
  $listener = Start-Process -FilePath $dotnet -ArgumentList @($assemblyPath,'--serve') -PassThru -WindowStyle Hidden
  Start-Sleep -Seconds 2
  $origin = (& $dotnet $assemblyPath --url 2>&1 | Out-String).Trim()
  if ($origin -notmatch '^http://') { throw $origin }
  foreach ($test in $tests) {
    $uri = $origin.TrimEnd('/') + $test.path
    $headers = @{ Origin = $origin.TrimEnd('/'); 'X-Q-Pet' = 'panel'; 'X-Q-Pet-Bridge' = 'companion' }
    $body = if ($test.body) { $test.body | ConvertTo-Json -Compress } else { $null }
    try {
      $response = if ($body) { Invoke-WebRequest -Uri $uri -Method $test.method -Headers $headers -Body $body -ContentType 'application/json' -UseBasicParsing }
                  else { Invoke-WebRequest -Uri $uri -Method $test.method -Headers $headers -UseBasicParsing }
      $status = [int]$response.StatusCode
    } catch { $status = [int]$_.Exception.Response.StatusCode }
    if ($status -ne $test.expected) { throw "$($test.method) $($test.path): expected $($test.expected), got $status" }
    Write-Host "PASS $($test.method) $($test.path) -> $status"
  }
} finally {
  & $dotnet $assemblyPath --stop-panel 2>&1 | Out-Null
  if ($listener -and !$listener.HasExited) { Stop-Process -Id $listener.Id -Force }
  $env:Q_PET_DATA_DIR = $null; $env:Q_PET_SUITE_ROOT = $null; $env:Q_PET_SESSIONS_DIR = $null; $env:Q_PET_HOME = $null
  if (Test-Path -LiteralPath $runDir) { Remove-Item -LiteralPath $runDir -Recurse -Force }
}