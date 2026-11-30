[CmdletBinding()]
param([string]$Version,[string]$OutputDirectory)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$root=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (!(Get-Command git -ErrorAction SilentlyContinue)) { throw 'Git for Windows is required.' }
$repoRoot=(& git -C $root rev-parse --show-toplevel 2>$null).Trim()
if ($LASTEXITCODE -ne 0 -or [IO.Path]::GetFullPath($repoRoot) -ne [IO.Path]::GetFullPath($root)) { throw 'Run from the repository Git checkout.' }
$dirty=@(& git -C $root status --porcelain)
if ($LASTEXITCODE -ne 0) { throw 'Unable to inspect Git status.' }
if ($dirty.Count) { throw 'Release packaging requires a clean working tree. Commit source changes first; ignored .runtime data is excluded.' }
$required=@('Install-QPetSuite.cmd','Start-QPetSuite.cmd','tools/Install-QPetSuite.ps1','tools/Start-QPetSuite.ps1','tools/Stop-QPetSuite.ps1','tools/suite/source_build.py','deploy/components.lock.json','vendor/llbot-core','vendor/llbot-ntqq','vendor/llbot-onebot11','vendor/astrbot','vendor/maibot','vendor/maibot-onebot')
foreach($item in $required){if(!(Test-Path -LiteralPath (Join-Path $root $item))){throw "Required integrated source is missing: $item"}}
$py=Get-Command python -ErrorAction SilentlyContinue
if(!$py){$py=Get-Command py -ErrorAction SilentlyContinue}
if(!$py){throw 'Python 3 is required to verify SHA256SUMS.txt.'}
if($py.Name -eq 'py.exe' -or $py.Name -eq 'py'){& $py.Source -3 (Join-Path $root 'tools/file-checksums.py')}else{& $py.Source (Join-Path $root 'tools/file-checksums.py')}
if($LASTEXITCODE -ne 0){throw 'Source checksum verification failed.'}
$commit=(& git -C $root rev-parse HEAD).Trim()
if($LASTEXITCODE -ne 0){throw 'Unable to resolve source commit.'}
$branch=(& git -C $root branch --show-current).Trim()
if([string]::IsNullOrWhiteSpace($Version)){$Version='q-pet-suite-'+(Get-Date -Format 'yyyy.MM.dd')+'-'+$commit.Substring(0,7)}
if($Version -notmatch '^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$'){throw 'Invalid version string.'}
if([string]::IsNullOrWhiteSpace($OutputDirectory)){if($env:RUNNER_TEMP){$OutputDirectory=Join-Path $env:RUNNER_TEMP 'qpet-release'}else{$OutputDirectory=Join-Path (Split-Path -Parent $root) 'Q-PET-release'}}
$out=[IO.Path]::GetFullPath($OutputDirectory)
if($out.StartsWith($root+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)){throw 'OutputDirectory must be outside the repository.'}
New-Item -ItemType Directory -Force -Path $out|Out-Null
$base="Q-PET-Suite-$Version-Windows-x64"
$archive=Join-Path $out "$base.zip"
$manifestPath=Join-Path $out "$base.manifest.json"
$checksumPath=Join-Path $out "$base.sha256"
$notesPath=Join-Path $out "$base-RELEASE-NOTES.md"
Remove-Item -LiteralPath $archive,$manifestPath,$checksumPath,$notesPath -Force -ErrorAction SilentlyContinue
& git -C $root archive --format=zip --prefix='Q-PET-Suite/' HEAD "--output=$archive"
if($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $archive -PathType Leaf)){throw 'git archive failed.'}
$manifest=[ordered]@{product='Q-PET Suite';version=$Version;target='Windows x64';packageType='Integrated source installer';sourceMode='Vendor';commit=$commit;branch=$branch;createdUtc=[DateTime]::UtcNow.ToString('o');components=@('Q-PET','LLBot','AstrBot','MaiBot');vendoredSources=@('llbot-core','llbot-ntqq','llbot-onebot11','astrbot','maibot','maibot-onebot');firstRun='Extract the ZIP and run Install-QPetSuite.cmd. The installer builds the vendored sources and prepares private runtimes.';credentials='No API keys, QQ login state, databases, logs, or local runtime state are included.'}
$manifestJson=$manifest|ConvertTo-Json -Depth 8
$startHere=@'
Q-PET Suite — Windows x64

1. Extract this complete ZIP to a writable folder (for example D:\Q-PET).
2. Open Q-PET-Suite and double-click Install-QPetSuite.cmd.
3. Keep the installer window open until it reports success.
4. In the unified component page, enter your model API base URL, API key, and model ID.
5. QQ is optional. If required, finish LLBot upstream authorization and login in its management page.

This is an integrated Vendor-source installer, not an offline prebuilt runtime.
The first installation downloads/builds managed runtimes and dependencies; internet access and free disk space are required.
Do not run from the ZIP preview. Later start with Start-QPetSuite.cmd.
No personal credentials, QQ sessions, databases, logs, or .runtime data are packaged.
See INSTALL-WINDOWS.md for details.
'@
$notes=@"
# Q-PET Suite $Version

- Windows x64 integrated source installer package.
- Includes Q-PET, LLBot, AstrBot, MaiBot and six vendored upstream source trees.
- Extract and run Install-QPetSuite.cmd.
- First install downloads/builds managed runtimes and dependencies; this is not an offline binary.
- Configure your own model API after installation. QQ login is optional.
- No personal credentials, QQ sessions, runtime state, databases, or logs are packaged.

Source commit: $commit
"@
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip=[IO.Compression.ZipFile]::Open($archive,[IO.Compression.ZipArchiveMode]::Update)
try{
 $utf8=New-Object System.Text.UTF8Encoding($false)
 foreach($pair in @(@{Name='Q-PET-Suite/RELEASE-MANIFEST.json';Content=$manifestJson},@{Name='Q-PET-Suite/START-HERE.txt';Content=$startHere})){
  $entry=$zip.CreateEntry($pair.Name,[IO.Compression.CompressionLevel]::Optimal);$stream=$entry.Open()
  try{$writer=[IO.StreamWriter]::new($stream,$utf8);try{$writer.Write($pair.Content)}finally{$writer.Dispose()}}finally{$stream.Dispose()}
 }
}finally{$zip.Dispose()}
$check=[IO.Compression.ZipFile]::OpenRead($archive)
try{
 $names=@($check.Entries|ForEach-Object{$_.FullName})
 foreach($name in @('Q-PET-Suite/Install-QPetSuite.cmd','Q-PET-Suite/Start-QPetSuite.cmd','Q-PET-Suite/INSTALL-WINDOWS.md','Q-PET-Suite/RELEASE-MANIFEST.json','Q-PET-Suite/START-HERE.txt')){if($names -notcontains $name){throw "Missing package entry: $name"}}
 foreach($name in @('astrbot','llbot-core','llbot-ntqq','llbot-onebot11','maibot','maibot-onebot')){if(!($names|Where-Object{$_ -like "Q-PET-Suite/vendor/$name/*"}|Select-Object -First 1)){throw "Missing vendor source: $name"}}
 if($names|Where-Object{$_ -match '^Q-PET-Suite/(\.git|\.runtime)(/|$)'}){throw 'Private Git/runtime data must not be packaged.'}
}finally{$check.Dispose()}
$manifestJson|Set-Content -LiteralPath $manifestPath -Encoding UTF8
$notes|Set-Content -LiteralPath $notesPath -Encoding UTF8
$hash=(Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
"$hash  $(Split-Path -Leaf $archive)"|Set-Content -LiteralPath $checksumPath -Encoding ASCII
Write-Host ''
Write-Host 'Q-PET Suite source installer package created and verified.' -ForegroundColor Green
Write-Host "Archive : $archive"
Write-Host "SHA-256 : $checksumPath"
Write-Host "Manifest: $manifestPath"
Write-Host "Commit  : $commit"
Write-Host "Version : $Version"
