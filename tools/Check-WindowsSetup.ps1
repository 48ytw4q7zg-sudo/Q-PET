$ErrorActionPreference='Stop'
New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\QPet-Deploy\Q-PET" | Out-Null
New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\QPet-Deploy\OpenQQ" | Out-Null
New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\QPet-Deploy\CLIProxyAPI" | Out-Null
"dotnet SDKs: $((dotnet --list-sdks) -join ', ')"
"node: $(node --version)"
"npm: $(npm.cmd --version)"
"python: $(python --version)"
"Python/SQLite: $(python -c "import sqlite3; print('OK')")"
"deploy root: $(Join-Path $env:USERPROFILE 'QPet-Deploy')"