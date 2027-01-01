@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Please install Python dependencies in .venv first. See README.md.
  pause
  exit /b 1
)
if exist "desktop\bin\Release\net10.0-windows\ChatInsight.exe" goto launch
dotnet build desktop\ChatInsight.csproj -c Release
if errorlevel 1 (
  pause
  exit /b 1
)
:launch
start "" "desktop\bin\Release\net10.0-windows\ChatInsight.exe" %*
