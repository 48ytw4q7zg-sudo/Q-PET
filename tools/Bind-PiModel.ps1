[CmdletBinding()]
param([Parameter(Mandatory)][string]$Provider,[string]$DefaultModel)
$ErrorActionPreference='Stop'
$source=Join-Path $env:USERPROFILE '.pi\agent\models.json'
$all=([IO.File]::ReadAllText($source,[Text.Encoding]::UTF8)|ConvertFrom-Json).providers
$binding=$all.PSObject.Properties[$Provider].Value
if(!$binding -or $binding.api -ne 'anthropic-messages'){throw 'Select an existing Anthropic Messages pi provider.'}
$uri=[Uri]$binding.baseUrl
if(!$uri.IsAbsoluteUri -or $uri.Scheme -notin @('http','https') -or $uri.Host -notin @('127.0.0.1','[::1]','::1') -or $uri.UserInfo -or $uri.Query -or $uri.Fragment){throw 'A literal local loopback provider is required.'}
$models=@($binding.models|ForEach-Object { $m=[ordered]@{};foreach($k in @('id','name','cost','reasoning','input','contextWindow','maxTokens','thinkingLevelMap')){if($_.PSObject.Properties[$k]){$m[$k]=$_.$k}};$m })
$ids=@($models|ForEach-Object {$_.id})
if(!$DefaultModel){$DefaultModel=if('glm-5.4' -in $ids){'glm-5.4'}else{$ids[0]}}
if($DefaultModel -notin $ids){throw 'Unknown default model.'}
$profile=[ordered]@{name='Q-PET local model';baseUrl=$uri.AbsoluteUri.TrimEnd('/');api='anthropic-messages';credentialRef=@{source='pi-provider';id=$Provider};defaultModel=$DefaultModel;models=$models}
$dir=Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Q-PET\social';[void][IO.Directory]::CreateDirectory($dir)
$dst=Join-Path $dir 'model-provider.json';$tmp=Join-Path $dir ([Guid]::NewGuid().ToString('N')+'.tmp');[IO.File]::WriteAllText($tmp,($profile|ConvertTo-Json -Depth 8),[Text.UTF8Encoding]::new($false))
if(Test-Path -LiteralPath $dst){[IO.File]::Replace($tmp,$dst,[NullString]::Value)}else{[IO.File]::Move($tmp,$dst)}
[pscustomobject]@{Bound=$Provider;Protocol=$profile.api;Models=$models.Count;Default=$DefaultModel}
