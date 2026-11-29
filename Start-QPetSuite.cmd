@echo off
setlocal
set "POWERSHELL_TELEMETRY_OPTOUT=1"
set "DOTNET_CLI_TELEMETRY_OPTOUT=1"
set "Q_PET_HOME=%~dp0.runtime\qpet"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\Start-QPetSuite.ps1" -Root "%~dp0.runtime\suite" %*
if errorlevel 1 (
  echo.
  echo The suite could not start. Read the error above.
  pause
  exit /b 1
)
