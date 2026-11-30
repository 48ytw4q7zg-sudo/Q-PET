[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Root,
    [Parameter(Mandatory = $true)][ValidateSet('llbot', 'astrbot', 'maibot')][string]$Component,
    [Parameter(Mandatory = $true)][ValidatePattern('^[0-9a-f]{32}$')][string]$InstanceId
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Import-Module (Join-Path $PSScriptRoot 'QPetSuite.psm1') -Force -DisableNameChecking
$transcribing = $false
$lifetimeJob = $null
try {
    # The controller has already selected the concrete installation. During
    # activation/rollback the public anchor can still select another generation;
    # following it again here would run that generation under this wrapper's PID.
    $Root = Resolve-QPetSuiteRoot $Root -IgnoreActivation
    $installation = Read-QPetSuiteJson (Join-Path $Root 'state\install.json')
    if (!$installation) { throw 'Suite installation metadata is missing.' }
    Assert-QPetSuiteInstallationLocation $Root $installation
    Assert-QPetSuiteInitialized $Root
    Set-QPetSuiteEnvironment $Root $installation
    # The job is owned by this wrapper. Even closing its console or crashing it
    # closes the handle and terminates its descendants instead of orphaning them.
    $lifetimeJob = New-QPetSuiteLifetimeJob
    $logs = Join-Path $Root 'logs'
    [void][IO.Directory]::CreateDirectory($logs)
    $log = Join-Path $logs ($Component + '.log')
    if ((Test-Path -LiteralPath $log) -and (Get-Item -LiteralPath $log).Length -gt 8MB) { Remove-Item -LiteralPath $log -Force }
    Start-Transcript -Path $log -Append | Out-Null
    $transcribing = $true
    $host.UI.RawUI.WindowTitle = 'Q-PET Suite - ' + $Component
    Write-Host 'Q-PET suite managed component. Close this window to stop this component.'
    Write-Host 'Complete first-run license/login prompts here if the upstream asks for them.'
    switch ($Component) {
        'llbot' {
            $node = Get-QPetSuiteProperty $installation.paths 'llbotExecutable'
            if ($node) {
                $plugins = $installation.paths.llbotPlugins
                foreach ($name in @('@luckylillia-dev/plugin-nt-protocol', '@luckylillia-dev/plugin-onebot11')) {
                    $package = Read-QPetSuiteJson (Join-Path (Join-Path $plugins $name) 'package.json')
                    if (!$package -or $package.name -cne $name -or
                        !(Test-Path -LiteralPath (Join-Path (Join-Path $plugins $name) 'lib/index.js') -PathType Leaf)) {
                        throw ('Missing locally built plugin: ' + $name + '. Rebuild/install the suite; automatic registry substitution is disabled.')
                    }
                }
                Set-Location -LiteralPath $installation.paths.llbotWorkingDirectory
                Invoke-QPetSuiteNative $node @($installation.paths.llbot, '--instance', 'qpet-suite', '--plugin-dir', $plugins,
                    '--plugin', '@luckylillia-dev/plugin-nt-protocol', '--plugin', '@luckylillia-dev/plugin-onebot11')
            } else {
                Set-Location -LiteralPath (Split-Path -Parent $installation.paths.llbot)
                $child = Start-Process -FilePath $installation.paths.llbot -WorkingDirectory (Get-Location).Path -PassThru
                $child.WaitForExit()
                if ($child.ExitCode -ne 0) { throw "LLBot exited with code $($child.ExitCode)." }
            }
        }
        'astrbot' {
            Set-Location -LiteralPath $installation.paths.astrbotInstance
            Invoke-QPetSuiteNative $installation.paths.astrbot @('run')
        }
        'maibot' {
            Set-Location -LiteralPath $installation.paths.maibotInstance
            Invoke-QPetSuiteNative $installation.paths.maibot @('run', '--directory', $installation.paths.maibotInstance)
        }
    }
} catch {
    Write-Error $_
    exit 1
} finally {
    if ($transcribing) { Stop-Transcript | Out-Null }
    if ($lifetimeJob) { $lifetimeJob.Dispose() }
}
