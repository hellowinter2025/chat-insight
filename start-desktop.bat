@echo off
setlocal
cd /d "%~dp0"
if exist "%USERPROFILE%\.dotnet\dotnet.exe" set "DOTNET_ROOT=%USERPROFILE%\.dotnet"
if defined DOTNET_ROOT set "PATH=%DOTNET_ROOT%;%PATH%"
if not exist ".venv\Scripts\python.exe" (
  echo Please install Python dependencies in .venv first. See README.md.
  pause
  exit /b 1
)
set "DOTNET=%USERPROFILE%\.dotnet\dotnet.exe"
if not exist "%DOTNET%" set "DOTNET=dotnet"
if exist "desktop\bin\Release\net10.0-windows\ChatInsight.exe" goto launch
"%DOTNET%" build desktop\ChatInsight.csproj -c Release
if errorlevel 1 (
  pause
  exit /b 1
)
:launch
start "" "desktop\bin\Release\net10.0-windows\ChatInsight.exe" %*
