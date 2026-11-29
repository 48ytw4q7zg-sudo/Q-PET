@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\Install-QPetSuite.ps1" %*
if errorlevel 1 (
  echo.
  echo Installation did not finish. Read the error above and run this installer again after fixing it.
  pause
  exit /b 1
)
pause
