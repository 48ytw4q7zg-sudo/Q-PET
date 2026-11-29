param([string] $OpenQqDir = (Join-Path $env:USERPROFILE 'QPet-Deploy\OpenQQ'))

$ErrorActionPreference = 'Stop'

$cmdPath = Join-Path $OpenQqDir 'openqq.cmd'
if (-not (Test-Path -LiteralPath $cmdPath -PathType Leaf)) {
    throw "OpenQQ launcher not found: $cmdPath"
}

Push-Location -LiteralPath $OpenQqDir
try {
    $doctor = & $cmdPath doctor | ConvertFrom-Json
} finally {
    Pop-Location
}

$missingExports = @($doctor.qq.missingExports).Count
$checks = @(
    [pscustomobject]@{ Check = 'platform'; Expected = 'win32'; Actual = $doctor.platform },
    [pscustomobject]@{ Check = 'arch'; Expected = 'x64'; Actual = $doctor.arch },
    [pscustomobject]@{ Check = 'detected.qq.valid'; Expected = 'True'; Actual = $doctor.detected.qq.valid },
    [pscustomobject]@{ Check = 'detected.native.ready'; Expected = 'True'; Actual = $doctor.detected.native.ready },
    [pscustomobject]@{ Check = 'detected.qqRunning'; Expected = 'False'; Actual = $doctor.detected.qqRunning },
    [pscustomobject]@{ Check = 'qq.supported'; Expected = 'True'; Actual = $doctor.qq.supported },
    [pscustomobject]@{ Check = 'qq.missingExports'; Expected = '0'; Actual = $missingExports.ToString() }
)

$checks | Format-Table -AutoSize

$failed = $checks | Where-Object { $_.Expected -ne [string] $_.Actual }
if ($failed) {
    Write-Host 'OpenQQ preflight FAILED. Fix rows where Actual differs from Expected.'
    exit 1
}

Write-Host "OpenQQ preflight PASSED. QQ version: $($doctor.qq.version), targetMatch: $($doctor.detected.qq.targetMatch)."
