[CmdletBinding()]
param([string]$Assembly,[switch]$Launch,[switch]$NoShortcut,[string]$QPetHome)
$ErrorActionPreference='Stop'
$repo=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$assets=Join-Path $repo 'desktop'
$base=if ([string]::IsNullOrWhiteSpace($QPetHome)) { Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Q-PET' } else { [IO.Path]::GetFullPath($QPetHome) }
$desk=Join-Path $base 'desktop'
$runtime=Join-Path $desk 'runtime.json'
if(!$Assembly){
    if(Test-Path -LiteralPath $runtime){$Assembly=([IO.File]::ReadAllText($runtime)|ConvertFrom-Json).assembly}
    else{throw 'Install using Install-Standalone.ps1 or Install-Codex.ps1 -Desktop first.'}
}
$dll=[IO.Path]::GetFullPath($Assembly);$builds=Join-Path $base 'builds'
if(!$dll.StartsWith($builds+'\',[StringComparison]::OrdinalIgnoreCase) -or !(Test-Path -LiteralPath $dll)){throw 'Install the Q-PET local service first.'}
$dotnet=(Get-Command dotnet.exe -ErrorAction Stop).Source
$leaseProtocol=(& $dotnet $dll --program-lease-protocol | Out-String).Trim()
if($LASTEXITCODE -ne 0 -or $leaseProtocol -cne '1'){throw 'Install the current lease-aware Q-PET panel before updating the desktop.'}
$activeProtocol=(& $dotnet $dll --active-program-protocol | Out-String).Trim()
if($LASTEXITCODE -ne 0 -or $activeProtocol -cne '1'){throw 'Install the current Q-PET launcher before updating the desktop.'}
$capability=Join-Path (Split-Path -Parent $dll) 'qpet-program-capability.json'
[IO.File]::WriteAllText($capability,(@{programLeaseProtocol=1;activeProgramProtocol=1;qpetHome=$base;
    dotnet=$dotnet;dotnetSha256=(Get-FileHash -LiteralPath $dotnet -Algorithm SHA256).Hash.ToLowerInvariant();
    assemblySha256=(Get-FileHash -LiteralPath $dll -Algorithm SHA256).Hash.ToLowerInvariant()}|ConvertTo-Json),[Text.UTF8Encoding]::new($false))
[void][IO.Directory]::CreateDirectory($desk)
foreach($file in @('package.json','package-lock.json','main.cjs','preload.cjs','window-geometry.cjs','icon.png','icon.ico')){Copy-Item -LiteralPath (Join-Path $assets $file) -Destination (Join-Path $desk $file) -Force}
$utf8=[Text.UTF8Encoding]::new($false)
$tmp=Join-Path $desk ([guid]::NewGuid().ToString('N')+'.tmp')
[IO.File]::WriteAllText($tmp,(@{assembly=$dll;dotnet=$dotnet;qpetHome=$base;programLeaseProtocol=1;activeProgramProtocol=1;
    dataHome=$(if($env:Q_PET_DATA_DIR){[IO.Path]::GetFullPath($env:Q_PET_DATA_DIR).TrimEnd('\','/')}else{$base});
    assemblySha256=(Get-FileHash -LiteralPath $dll -Algorithm SHA256).Hash.ToLowerInvariant();
    desktopMainSha256=(Get-FileHash -LiteralPath (Join-Path $desk 'main.cjs') -Algorithm SHA256).Hash.ToLowerInvariant()}|ConvertTo-Json),$utf8)
if(Test-Path -LiteralPath $runtime){[IO.File]::Replace($tmp,$runtime,[NullString]::Value)}else{[IO.File]::Move($tmp,$runtime)}
$electron=Join-Path $desk 'node_modules\electron\dist\electron.exe'
$wanted=([IO.File]::ReadAllText((Join-Path $desk 'package.json'))|ConvertFrom-Json).dependencies.electron
$version=Join-Path $desk 'node_modules\electron\dist\version'
if(!(Test-Path -LiteralPath $electron) -or !(Test-Path -LiteralPath $version) -or ([IO.File]::ReadAllText($version).Trim().TrimStart('v') -ne $wanted)){
    Push-Location -LiteralPath $desk
    try{
        & (Get-Command npm.cmd).Source ci --ignore-scripts --no-fund --no-audit
        if($LASTEXITCODE -ne 0){throw 'Electron dependency installation failed.'}
        & (Get-Command node.exe).Source (Join-Path $desk 'node_modules\electron\install.js')
        if($LASTEXITCODE -ne 0){throw 'Official Electron runtime download failed.'}
    }finally{Pop-Location}
}
if(!(Test-Path -LiteralPath $electron) -or ([IO.File]::ReadAllText($version).Trim().TrimStart('v') -ne $wanted)){throw 'Electron version check failed.'}
$linkPath=$null
if(!$NoShortcut){
$shell=New-Object -ComObject WScript.Shell
$linkPath=Join-Path ([Environment]::GetFolderPath('Programs')) 'Q-PET Desktop.lnk'
$link=$shell.CreateShortcut($linkPath);$link.TargetPath=$electron;$link.Arguments='"'+$desk+'"';$link.WorkingDirectory=$desk;$link.IconLocation=Join-Path $desk 'icon.ico';$link.Save()
}
if($Launch){Start-Process -FilePath $electron -ArgumentList ('"'+$desk+'"') -WorkingDirectory $desk}
[pscustomobject]@{DesktopDirectory=$desk;Electron=$wanted;Shortcut=$linkPath}
