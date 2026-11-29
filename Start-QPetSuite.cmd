@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\Start-QPetSuite.ps1" %*
if errorlevel 1 (
  echo.
  echo The suite could not start. Read the error above.
  pause
  exit /b 1
)
