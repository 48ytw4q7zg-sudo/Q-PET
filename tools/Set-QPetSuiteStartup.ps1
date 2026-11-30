[CmdletBinding()]
param([string]$Root, [switch]$Disable, [switch]$Json)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Import-Module (Join-Path $PSScriptRoot 'suite\QPetSuite.psm1') -Force -DisableNameChecking
try {
    $Root = Get-QPetSuiteAnchorRoot (Resolve-QPetSuiteRoot $Root)
    Assert-QPetSuiteWindows
    $controller = Join-Path $Root 'control\tools\Start-QPetSuite.ps1'
    if (!(Test-Path -LiteralPath $controller -PathType Leaf)) { throw 'Install the suite before enabling login startup.' }
    $folder = [Environment]::GetFolderPath('Startup')
    $linkPath = Join-Path $folder 'Q-PET Suite.lnk'
    $powerShell = Get-QPetSuitePowerShell
    $arguments = (@('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $controller, '-Root', $Root) |
        ForEach-Object { ConvertTo-QPetSuiteArgument $_ }) -join ' '
    $shell = New-Object -ComObject WScript.Shell
    try {
        $link = $shell.CreateShortcut($linkPath)
        try {
            if ((Test-Path -LiteralPath $linkPath) -and ($link.TargetPath -ine $powerShell -or $link.Arguments -cne $arguments)) {
                throw 'The existing Q-PET Suite startup shortcut belongs to another installation.'
            }
            if ($Disable) {
                if (Test-Path -LiteralPath $linkPath) { Remove-Item -LiteralPath $linkPath -Force }
            } else {
                $link.TargetPath = $powerShell
                $link.Arguments = $arguments
                $link.WorkingDirectory = $Root
                $link.WindowStyle = 7
                $link.Description = 'Q-PET, LLBot, AstrBot and MaiBot'
                $link.Save()
                # Retire only the exact standalone Q-PET shortcut; leave other user startup entries intact.
                $standalone = Join-Path $folder 'Q-PET Desktop.lnk'
                if (Test-Path -LiteralPath $standalone) {
                    $old = $shell.CreateShortcut($standalone)
                    try {
                        $installation = Read-QPetSuiteJson (Join-Path $Root 'state/install.json')
                        $qpetHome = Get-QPetSuiteProperty $installation 'qpetHome'
                        if (!$qpetHome) { $qpetHome = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Q-PET' }
                        $desk = Join-Path $qpetHome 'desktop'
                        if ($old.TargetPath -ieq (Join-Path $desk 'node_modules\electron\dist\electron.exe') -and
                            $old.Arguments -ceq ('"' + $desk + '" --qpet-login')) { Remove-Item -LiteralPath $standalone -Force }
                    } finally { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($old) }
                }
            }
        } finally { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($link) }
    } finally { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($shell) }
    $result = Get-QPetSuiteStartup $Root
    if ($Json) { $result | ConvertTo-Json -Compress } else { $result }
} catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }
