[CmdletBinding()]
param([string]$CubismCore,[switch]$Desktop,[switch]$Standalone,[switch]$StartOnLogin,
      [ValidateSet('proxy','pi','codex')][string]$Agent)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$dotnet = (Get-Command dotnet.exe -ErrorAction Stop).Source
$codex = if(!$Standalone){(Get-Command codex.cmd -ErrorAction Stop).Source}
$data = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Q-PET'
$hadSocialSettings=Test-Path -LiteralPath (Join-Path $data 'social\settings.json')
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
$hadRegistration=$false
if(!$Standalone){
    $previous = & $codex mcp get q-pet --json 2>&1
    $hadRegistration = $LASTEXITCODE -eq 0
    if (!$hadRegistration -and ($previous -join ' ') -notmatch "No MCP server named 'q-pet' found") {throw 'Could not inspect the existing Codex registration.'}
}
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
if(!$Standalone){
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
if (!$hadRegistration -or $oldDll -ne $dll -or $previous.transport.command -ne $dotnet) {
    & $codex mcp add q-pet -- $dotnet $dll --mcp
    if($LASTEXITCODE -ne 0){throw 'Codex MCP registration failed.'}
}
}
& (Join-Path $PSScriptRoot 'Bind-PiModel.ps1') -Auto
if($Standalone -or $Desktop -or $StartOnLogin -or (Test-Path -LiteralPath (Join-Path $data 'desktop\runtime.json'))){
    & (Join-Path $PSScriptRoot 'Install-Desktop.ps1') -Assembly $dll
}
$panelUrl=(& $dotnet $dll --activate-build).Trim()
if($LASTEXITCODE -ne 0){throw 'The installed Q-PET build did not become the active server.'}
$local=[uri]$panelUrl
if($local.Scheme -ne 'http' -or $local.Host -ne '127.0.0.1' -or $local.PathAndQuery -ne '/' -or $local.UserInfo -or $local.Fragment){throw 'Invalid local panel address.'}
$origin=$local.GetLeftPart([UriPartial]::Authority)
$headers=@{'X-Q-Pet'='panel';Origin=$origin}
if($Agent){
    $current=Invoke-RestMethod -Uri ($origin+'/api/social/state') -Headers $headers
    if(!$current.agent.available.$Agent){throw "The requested local agent '$Agent' was not detected."}
    if($Agent -ne 'proxy' -and !$current.model.available){throw 'No local model binding yet. Run Bind-PiModel.ps1 -Provider with an existing local pi provider, then retry.'}
    $fields=@{agentBackend=$Agent;modelEnabled=[bool]$current.model.available}
    if($current.model.available -and $current.settings.modelId -cnotin @($current.model.models)){$fields.modelId=$current.model.defaultModel}
    if(!$hadSocialSettings -and $Standalone -and $StartOnLogin){$fields.proactiveEnabled=$true;$fields.channel='desktop'}
    $body=$fields|ConvertTo-Json -Compress
    Invoke-RestMethod -Uri ($origin+'/api/social/settings') -Headers $headers -ContentType 'application/json' -Method Post -Body $body|Out-Null
}
if($StartOnLogin){
    $startup=Invoke-RestMethod -Uri ($origin+'/api/startup') -Headers $headers -ContentType 'application/json' -Method Post -Body '{"enabled":true}'
    if(!$startup.enabled){throw $startup.status}
}
[pscustomobject]@{Pet='Q-PET';PanelAssembly=$dll;PanelUrl=$panelUrl;Standalone=[bool]$Standalone;RegisteredWithCodex=(!$Standalone)}
