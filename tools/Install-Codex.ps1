[CmdletBinding()]
param([string]$CubismCore,[switch]$Desktop)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$dotnet = (Get-Command dotnet.exe -ErrorAction Stop).Source
$codex = (Get-Command codex.cmd -ErrorAction Stop).Source
$data = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Q-PET'
$codexRoot = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }
$sourcePet = Join-Path $repo 'pets\q-pet'
$destination = Join-Path ([IO.Path]::GetFullPath($codexRoot)) 'pets\q-pet'
$ledger = Join-Path $repo 'SHA256SUMS.txt'
$utf8 = [Text.UTF8Encoding]::new($false)

foreach ($line in [IO.File]::ReadAllLines($ledger,$utf8)) {
    $digest,$relative = $line -split '  ',2
    $path = [IO.Path]::GetFullPath((Join-Path $repo $relative))
    if (!$path.StartsWith($repo+'\',[StringComparison]::OrdinalIgnoreCase) -or
        $digest -notmatch '^[0-9a-f]{64}$' -or (Get-FileHash -LiteralPath $path).Hash -ne $digest) {
        throw "Resource checksum failed for $relative"
    }
}
$revision = (Get-FileHash -LiteralPath $ledger).Hash.Substring(0,16).ToLowerInvariant()
$builds = Join-Path $data 'builds'
$app = Join-Path $builds $revision
$dll = Join-Path $app 'QPet.Panel.dll'
$previous = & $codex mcp get q-pet --json 2>&1
$hadRegistration = $LASTEXITCODE -eq 0
if (!$hadRegistration -and ($previous -join ' ') -notmatch "No MCP server named 'q-pet' found") {throw 'Could not inspect the existing Codex registration.'}
if ($hadRegistration) {
    $previous = ($previous -join "`n") | ConvertFrom-Json
    $oldDll = @($previous.transport.args)[0]
    if (!$oldDll -or ![IO.Path]::GetFullPath($oldDll).StartsWith($builds+'\',[StringComparison]::OrdinalIgnoreCase)) {
        throw 'The q-pet MCP name belongs to another installation.'
    }
}
if (!(Test-Path -LiteralPath $dll)) {
    [IO.Directory]::CreateDirectory($builds) | Out-Null
    $staging = Join-Path $builds ('stage-'+[Guid]::NewGuid().ToString('N'))
    & $dotnet publish (Join-Path $repo 'panel\QPet.Panel.csproj') -c Release --no-self-contained -p:UseAppHost=false -o $staging --nologo -v quiet
    if ($LASTEXITCODE -ne 0) {throw 'Q-PET panel build failed.'}
    if (!(Test-Path -LiteralPath (Join-Path $staging 'model\q-pet.moc3'))) {throw 'Q-PET model missing from build.'}
    [IO.Directory]::Move($staging,$app)
}
foreach($part in @('www\app.mjs','www\renderer.mjs','www\assets\spritesheet.webp','model\q-pet.moc3')) {
    if (!(Test-Path -LiteralPath (Join-Path $app $part))) {throw "Missing panel resource $part"}
}
if ($CubismCore) {
    $core = Get-Item -LiteralPath $CubismCore
    if($core.Name -ine 'live2dcubismcore.min.js' -or $core.PSIsContainer -or $core.Length -gt 8MB) {throw 'Choose the official Cubism Web Core file.'}
    $hash=(Get-FileHash -LiteralPath $core.FullName).Hash
    $runtime = Join-Path (Join-Path $data 'runtime') $hash.Substring(0,16).ToLowerInvariant()
    [IO.Directory]::CreateDirectory($runtime) | Out-Null
    $localCore=Join-Path $runtime 'live2dcubismcore.min.js'
    if (!(Test-Path -LiteralPath $localCore)) {[IO.File]::Copy($core.FullName,$localCore)}
    if ((Get-FileHash -LiteralPath $localCore).Hash -ne $hash) {throw 'Local Core copy differs.'}
    & $dotnet $dll --use-core $localCore
    if ($LASTEXITCODE -ne 0) {throw 'Cubism validation failed.'}
}
$manifest=Join-Path $destination 'pet.json'
if ((Test-Path -LiteralPath $manifest) -and (([IO.File]::ReadAllText($manifest,$utf8)|ConvertFrom-Json).id -cne 'q-pet')) {throw 'Another native pet occupies the q-pet directory.'}
[IO.Directory]::CreateDirectory($destination) | Out-Null
foreach($file in @('spritesheet.webp','pet.json')) {
    $src=Join-Path $sourcePet $file; $dst=Join-Path $destination $file
    if((Test-Path -LiteralPath $dst) -and (Get-FileHash -LiteralPath $dst).Hash -eq (Get-FileHash -LiteralPath $src).Hash){continue}
    $pending=Join-Path $destination ('install-'+[Guid]::NewGuid().ToString('N')+'.tmp')
    [IO.File]::Copy($src,$pending)
    if(Test-Path -LiteralPath $dst){[IO.File]::Replace($pending,$dst,[NullString]::Value)}else{[IO.File]::Move($pending,$dst)}
}
if ($hadRegistration -and $oldDll -ne $dll) {
    # The new launcher speaks the existing per-user pipe protocol and checks mutex release.
    & $dotnet $dll --stop-panel
    if($LASTEXITCODE -ne 0){throw 'Previous Q-PET panel is still running.'}
}
if (!$hadRegistration -or $oldDll -ne $dll -or $previous.transport.command -ne $dotnet) {
    & $codex mcp add q-pet -- $dotnet $dll --mcp
    if($LASTEXITCODE -ne 0){throw 'Codex MCP registration failed.'}
}
if($Desktop -or (Test-Path -LiteralPath (Join-Path $data 'desktop\runtime.json'))){& (Join-Path $PSScriptRoot 'Install-Desktop.ps1')}
[pscustomobject]@{Pet='Q-PET';NativeDirectory=$destination;PanelAssembly=$dll;McpServer='q-pet'}
