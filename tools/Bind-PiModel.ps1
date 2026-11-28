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
$presetPath=Join-Path (Split-Path $PSScriptRoot -Parent) 'profiles\local-pi.json'
$preset=[IO.File]::ReadAllText($presetPath,$utf8)|ConvertFrom-Json
if($PSCmdlet.ParameterSetName -eq 'Auto' -and (Test-Path -LiteralPath $dest)){
    return [pscustomobject]@{State='Existing profile preserved'}
}
$all=if(Test-Path -LiteralPath $source){([IO.File]::ReadAllText($source,$utf8)|ConvertFrom-Json).providers}
$environmentBinding=$false
if(!$all -and $PSCmdlet.ParameterSetName -eq 'Explicit'){throw 'The local pi model catalog was not found.'}
if($PSCmdlet.ParameterSetName -eq 'Auto'){
    $ids=@($preset.models.id)
    $matches=@(foreach($entry in @($all.PSObject.Properties|Where-Object {$_})){
        $b=$entry.Value
        if($b.baseUrl -and $b.api -ceq $preset.api -and $b.baseUrl.TrimEnd('/') -ceq $preset.baseUrl.TrimEnd('/') -and
            !@($ids|Where-Object {$_ -cnotin @($b.models.id)}).Count){$entry.Name}
    })
    $settings=Join-Path $PiDirectory 'settings.json'
    $selected=if(Test-Path -LiteralPath $settings){([IO.File]::ReadAllText($settings,$utf8)|ConvertFrom-Json).defaultProvider}
    if($selected -and $selected -cin $matches){$Provider=$selected}
    elseif($matches.Count -eq 1){$Provider=$matches[0]}
    elseif(!$matches.Count -and ![string]::IsNullOrWhiteSpace($env:Q_PET_MODEL_KEY)){$environmentBinding=$true}
    else{return [pscustomobject]@{State=if($matches.Count){'Multiple matching pi providers; select one using -Provider'}else{'No matching local pi provider or Q_PET_MODEL_KEY environment binding'}}}
}
$binding=if($environmentBinding){$preset}else{
    $entry=$all.PSObject.Properties[$Provider]
    if(!$entry -or $entry.Value.api -ne 'anthropic-messages'){throw 'Select an existing Anthropic Messages pi provider.'}
    $entry.Value
}
$uri=[Uri]$binding.baseUrl
if(!$uri.IsAbsoluteUri -or $uri.Scheme -notin @('http','https') -or $uri.Host -notin @('127.0.0.1','[::1]','::1') -or $uri.UserInfo -or $uri.Query -or $uri.Fragment){throw 'A literal local loopback provider is required.'}
$models=@($binding.models|ForEach-Object {
    $m=[ordered]@{}
    foreach($k in @('id','name','cost','reasoning','input','contextWindow','maxTokens','thinkingLevelMap')){if($_.PSObject.Properties[$k]){$m[$k]=$_.$k}}
    $m
})
$name='Q-PET local model'
if($PSCmdlet.ParameterSetName -eq 'Auto'){$models=@($preset.models);$name=$preset.name;if(!$DefaultModel){$DefaultModel=$preset.defaultModel}}
$ids=@($models|ForEach-Object {$_.id})
if(!$DefaultModel){$DefaultModel=if('glm-5.4' -cin $ids){'glm-5.4'}else{$ids[0]}}
if($DefaultModel -cnotin $ids){throw 'Unknown default model.'}
$ref=if($environmentBinding){@{source='env';id='Q_PET_MODEL_KEY'}}else{@{source='pi-provider';id=$Provider}}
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
