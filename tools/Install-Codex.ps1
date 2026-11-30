[CmdletBinding()]
param([string]$CubismCore,[switch]$Desktop,[switch]$Standalone,[switch]$StartOnLogin,[switch]$NoStart,[switch]$StageProgram,[string]$QPetHome,
      [ValidateSet('proxy','pi','codex')][string]$Agent)
$ErrorActionPreference = 'Stop'
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
if ($NoStart -and $StartOnLogin) { throw '-NoStart cannot enable login startup. Apply startup settings after installation.' }
if ($StageProgram -and (!$NoStart -or !$Standalone -or $StartOnLogin -or $CubismCore)) { throw 'Program staging requires a standalone, stopped build without registration or user data.' }
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$dotnet = (Get-Command dotnet.exe -ErrorAction Stop).Source
$codex = if(!$Standalone){(Get-Command codex.cmd -ErrorAction Stop).Source}
$data = if ([string]::IsNullOrWhiteSpace($QPetHome)) { Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Q-PET' } else { [IO.Path]::GetFullPath($QPetHome) }
$env:Q_PET_HOME = $data
$hadSocialSettings=Test-Path -LiteralPath (Join-Path $data 'social\settings.json')
$restartDesktop=$null
$desk=Join-Path $data 'desktop'
$runningStamp=Join-Path $data 'desktop-status.json'
if(!$StageProgram -and (Test-Path -LiteralPath $runningStamp)){
    try{
        $desktopPid=([IO.File]::ReadAllText($runningStamp)|ConvertFrom-Json).pid
        $candidate=Get-Process -Id $desktopPid -ErrorAction Stop
        $owned=Join-Path $desk 'node_modules\electron\dist\electron.exe'
        if($candidate.Path -ieq $owned){
            foreach($part in @('main.cjs','preload.cjs','window-geometry.cjs')){
                $old=Join-Path $desk $part;$new=Join-Path (Join-Path $repo 'desktop') $part
                if(!(Test-Path -LiteralPath $old) -or (Get-FileHash -LiteralPath $old).Hash -ne (Get-FileHash -LiteralPath $new).Hash){$restartDesktop=$candidate;break}
            }
        }
    }catch [Microsoft.PowerShell.Commands.ProcessCommandException]{} catch [ArgumentException]{}
}
$codexRoot = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }
$sourcePet = Join-Path $repo 'pets\q-pet'
$destination = Join-Path ([IO.Path]::GetFullPath($codexRoot)) 'pets\q-pet'
$ledger = Join-Path $repo 'SHA256SUMS.txt'
$utf8 = [Text.UTF8Encoding]::new($false)

function Get-QPetResourceDigest([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -and $item.LinkType -eq 'SymbolicLink') {
        $sha = [Security.Cryptography.SHA256]::Create()
        try {
            $bytes = [Text.Encoding]::UTF8.GetBytes([string]@($item.Target)[0])
            return ([BitConverter]::ToString($sha.ComputeHash($bytes))).Replace('-', '').ToLowerInvariant()
        } finally { $sha.Dispose() }
    }
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

foreach ($line in [IO.File]::ReadAllLines($ledger,$utf8)) {
    $digest,$relative = $line -split '  ',2
    $path = [IO.Path]::GetFullPath((Join-Path $repo $relative))
    if (!$path.StartsWith($repo+'\',[StringComparison]::OrdinalIgnoreCase) -or
        $digest -notmatch '^[0-9a-f]{64}$' -or (Get-QPetResourceDigest $path) -cne $digest) {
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
    & $dotnet publish (Join-Path $repo 'panel\QPet.Panel.csproj') -c Release --no-self-contained -p:UseAppHost=false --disable-build-servers -p:UseSharedCompilation=false -o $staging --nologo -v quiet
    if ($LASTEXITCODE -ne 0) {throw 'Q-PET panel build failed.'}
    if (!(Test-Path -LiteralPath (Join-Path $staging 'model\q-pet.moc3'))) {throw 'Q-PET model missing from build.'}
    [IO.Directory]::Move($staging,$app)
}
foreach($part in @('www\app.mjs','www\renderer.mjs','www\hd-stage.mjs','www\hit-test.mjs','www\desktop.html','www\desktop.css','www\desktop.mjs','www\task-cards.mjs','www\assets\spritesheet.webp','model\q-pet.moc3','hd\poses.json','providers\cc-switch.py')) {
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
if($Standalone -or $Desktop -or $StartOnLogin -or (Test-Path -LiteralPath (Join-Path $data 'desktop\runtime.json'))){
    & (Join-Path $PSScriptRoot 'Install-Desktop.ps1') -Assembly $dll -QPetHome $data -NoShortcut:$StageProgram
}
if ($NoStart) {
    [pscustomobject]@{Pet='Q-PET';PanelAssembly=$dll;PanelUrl=$null;Standalone=[bool]$Standalone;RegisteredWithCodex=(!$Standalone);Started=$false}
    return
}
$panelUrl=(& $dotnet $dll --activate-build).Trim()
if($LASTEXITCODE -ne 0){throw 'The installed Q-PET build did not become the active server.'}
$local=[uri]$panelUrl
if($local.Scheme -ne 'http' -or $local.Host -ne '127.0.0.1' -or $local.PathAndQuery -ne '/' -or $local.UserInfo -or $local.Fragment){throw 'Invalid local panel address.'}
$origin=$local.GetLeftPart([UriPartial]::Authority)
$headers=@{'X-Q-Pet'='panel';Origin=$origin}
if($Agent){
    $current=Invoke-RestMethod -Uri ($origin+'/api/social/state') -Headers $headers
    if($current.configurationOwner.managedBySuite){
        # A suite install passes a bootstrap Agent value, but its saved API,
        # enable switch and selected agent belong to suite.json, including upgrades.
        Write-Host 'Model and QQ settings are managed by Integrated components; preserving the saved suite configuration.'
    }else{
        if(!$current.agent.available.$Agent){throw "The requested local agent '$Agent' was not detected."}
        $fields=@{agentBackend=$Agent;modelEnabled=[bool]$current.model.available}
        if($current.model.available -and $current.settings.modelId -cnotin @($current.model.models)){$fields.modelId=$current.model.defaultModel}
        if(!$hadSocialSettings -and $Standalone -and $StartOnLogin){$fields.proactiveEnabled=$true;$fields.channel='desktop'}
        $body=$fields|ConvertTo-Json -Compress
        Invoke-RestMethod -Uri ($origin+'/api/social/settings') -Headers $headers -ContentType 'application/json' -Method Post -Body $body|Out-Null
    }
}
if($StartOnLogin){
    $startup=Invoke-RestMethod -Uri ($origin+'/api/startup') -Headers $headers -ContentType 'application/json' -Method Post -Body '{"enabled":true}'
    if(!$startup.enabled){throw $startup.status}
}
if($restartDesktop -and !$restartDesktop.HasExited){
    if(!$restartDesktop.CloseMainWindow() -or !$restartDesktop.WaitForExit(6000)){throw '请从托盘退出 Q-PET，再重新打开桌宠以加载新的窗口布局。'}
    & $dotnet $dll --desktop
    if($LASTEXITCODE -ne 0){throw '更新后未能重新打开桌宠。'}
}
[pscustomobject]@{Pet='Q-PET';PanelAssembly=$dll;PanelUrl=$panelUrl;Standalone=[bool]$Standalone;RegisteredWithCodex=(!$Standalone)}
