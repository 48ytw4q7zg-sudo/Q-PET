[CmdletBinding(DefaultParameterSetName='Auto')]
param(
    [Parameter(Mandatory,ParameterSetName='Explicit')][string]$Provider,
    [Parameter(ParameterSetName='Auto')][switch]$Auto,
    [string]$DefaultModel,
    [string]$PiDirectory=(Join-Path $env:USERPROFILE '.pi\agent'),
    [string]$DataDirectory=([IO.Path]::Combine([Environment]::GetFolderPath('LocalApplicationData'),'Q-PET'))
)
$ErrorActionPreference='Stop'
$utf8=[Text.UTF8Encoding]::new($false)
$dir=Join-Path $DataDirectory 'social'
$dest=Join-Path $dir 'model-provider.json'
$source=Join-Path $PiDirectory 'models.json'
if($PSCmdlet.ParameterSetName -eq 'Auto' -and (Test-Path -LiteralPath $dest)){
    return [pscustomobject]@{State='Existing profile preserved'}
}
$all=if(Test-Path -LiteralPath $source){([IO.File]::ReadAllText($source,$utf8)|ConvertFrom-Json).providers}
if(!$all -and $PSCmdlet.ParameterSetName -eq 'Explicit'){throw 'The local pi model catalog was not found.'}
if($PSCmdlet.ParameterSetName -eq 'Auto'){
    $matches=@(foreach($entry in @($all.PSObject.Properties|Where-Object {$_})){
        $b=$entry.Value
        $address=$null
        if($b.api -ceq 'anthropic-messages' -and [uri]::TryCreate($b.baseUrl,[UriKind]::Absolute,[ref]$address) -and $address.IsLoopback -and $b.models){$entry.Name}
    })
    $settings=Join-Path $PiDirectory 'settings.json'
    $selected=if(Test-Path -LiteralPath $settings){([IO.File]::ReadAllText($settings,$utf8)|ConvertFrom-Json).defaultProvider}
    if($selected -and $selected -cin $matches){$Provider=$selected}
    elseif($matches.Count -eq 1){$Provider=$matches[0]}
    else{return [pscustomobject]@{State=if($matches.Count){'Multiple matching pi providers; select one using -Provider'}else{'No local pi provider found'}}}
}
$entry=$all.PSObject.Properties[$Provider]
if(!$entry -or $entry.Value.api -ne 'anthropic-messages'){throw 'Select an existing Anthropic Messages pi provider.'}
$binding=$entry.Value
$uri=[Uri]$binding.baseUrl
if(!$uri.IsAbsoluteUri -or $uri.Scheme -notin @('http','https') -or $uri.Host -notin @('127.0.0.1','[::1]','::1') -or $uri.UserInfo -or $uri.Query -or $uri.Fragment){throw 'A literal local loopback provider is required.'}
$models=@($binding.models|ForEach-Object {
    $m=[ordered]@{}
    foreach($k in @('id','name','cost','reasoning','input','contextWindow','maxTokens','thinkingLevelMap')){if($_.PSObject.Properties[$k]){$m[$k]=$_.$k}}
    $m
})
$name='Q-PET local model'
$ids=@($models|ForEach-Object {$_.id})
if(!$DefaultModel){$DefaultModel=if('glm-5.4' -cin $ids){'glm-5.4'}else{$ids[0]}}
if($DefaultModel -cnotin $ids){throw 'Unknown default model.'}
$ref=@{source='pi-provider';id=$Provider}
$profile=[ordered]@{name=$name;baseUrl=$uri.AbsoluteUri.TrimEnd('/');api='anthropic-messages';credentialRef=$ref;defaultModel=$DefaultModel;models=$models}
[void][IO.Directory]::CreateDirectory($dir)
$tmp=Join-Path $dir ([Guid]::NewGuid().ToString('N')+'.tmp')
try{
    [IO.File]::WriteAllText($tmp,($profile|ConvertTo-Json -Depth 9),$utf8)
    if(Test-Path -LiteralPath $dest){
        if($PSCmdlet.ParameterSetName -eq 'Auto'){return [pscustomobject]@{State='Existing profile preserved'}}
        [IO.File]::Replace($tmp,$dest,[NullString]::Value)
    }else{[IO.File]::Move($tmp,$dest)}
}finally{if([IO.File]::Exists($tmp)){[IO.File]::Delete($tmp)}}
[pscustomobject]@{State='Bound';Protocol=$profile.api;Models=$models.Count;Default=$DefaultModel}
