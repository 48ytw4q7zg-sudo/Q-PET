[CmdletBinding()]
param([switch]$Plan)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$manifest = Get-Content -LiteralPath (Join-Path $repo 'deploy\components.lock.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$vendors = @('llbot-core','llbot-ntqq','llbot-onebot11','astrbot','maibot','maibot-onebot')
$missing = $vendors | Where-Object { !(Test-Path -LiteralPath (Join-Path $repo ('vendor\'+$_)) -PathType Container) }
if ($missing) { throw ('Missing vendor source directories: ' + ($missing -join ', ')) }
$built = [ordered]@{}
foreach ($id in $vendors) {
  $files = @(Get-ChildItem -LiteralPath (Join-Path $repo ('vendor\'+$id)) -Recurse -File -Force)
  $built[$id] = [ordered]@{ files = $files.Count; bytes = ($files | Measure-Object Length -Sum).Sum }
}
if ($Plan) {
  [pscustomobject]@{ schemaVersion = 1; mode = 'plan'; repo = $repo; sources = $built;
    steps = @('Copy vendor trees to .runtime/build', 'Prepare managed Node 24, Yarn 4.18.0, pnpm 10.28.2, Bun 1.2.1 and Python 3.12/3.13',
      'Restore NTQQ native/production from the locked official artifact', 'Build LLBot core and plugins', 'Build AstrBot wheel and dashboard',
      'Build MaiBot wheel, dashboard and bridge plugins', 'Record source fingerprints and artifact hashes') } | ConvertTo-Json -Depth 10
  exit 0
}
$buildRoot = Join-Path $repo '.runtime\build\vendor-' + (Get-Date -Format yyyyMMdd-HHmmss)
$staging = Join-Path $buildRoot 'src'
[void][IO.Directory]::CreateDirectory($staging)
foreach ($id in $vendors) {
  Copy-Item -Path (Join-Path $repo ('vendor\'+$id)) -Destination (Join-Path $staging $id) -Recurse -Force
}
$summary = [ordered]@{ schemaVersion = 1; createdAt = [DateTime]::UtcNow.ToString('o'); staging = $staging;
  sources = $built; note = 'Source trees staged. Toolchain provisioning and upstream builds remain in the installer entry point.' }
Write-QPetSuiteJson (Join-Path $buildRoot 'source-manifest.json') $summary
$summary | ConvertTo-Json -Depth 10