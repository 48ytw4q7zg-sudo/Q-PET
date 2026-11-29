@echo off
setlocal
set "QPET_REPO=%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\Install-QPetSuite.ps1" -Root "%~dp0.runtime\suite" -QPetHome "%~dp0.runtime\qpet" -SourceMode Vendor %*
if errorlevel 1 (
  echo.
  echo Installation did not finish. Read the error above and run this installer again after fixing it.
  pause
  exit /b 1
)
pause