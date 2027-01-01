@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
REM 用户目录安装的 .NET（%USERPROFILE%\.dotnet）需要 DOTNET_ROOT 才能被 exe 找到
if exist "%USERPROFILE%\.dotnet\dotnet.exe" set "DOTNET_ROOT=%USERPROFILE%\.dotnet"
if defined DOTNET_ROOT set "PATH=%DOTNET_ROOT%;%PATH%"

REM 优先启动原生 Windows 桌面客户端（WPF + WebView2）
set "EXE=desktop\bin\Release\net10.0-windows\ChatInsight.exe"
if exist "%EXE%" goto launch

REM 尚未编译：找到 .NET 10 SDK 后自动编译一次
set "DOTNET=%USERPROFILE%\.dotnet\dotnet.exe"
if exist "%DOTNET%" goto have_dotnet
set "DOTNET=dotnet"
where dotnet >nul 2>&1
if errorlevel 1 goto no_dotnet

:have_dotnet
if not exist ".venv\Scripts\python.exe" (
    echo 未找到 .venv，请先在项目目录执行：
    echo   python -m venv .venv ^&^& .venv\Scripts\python -m pip install -r requirements.txt
    pause
    exit /b 1
)
echo 首次启动，正在编译原生桌面客户端（需要 .NET 10 SDK，约 1 分钟）...
"%DOTNET%" build desktop\ChatInsight.csproj -c Release
if errorlevel 1 (
    echo 编译失败，回退到浏览器版...
    call "%~dp0start-web.bat"
    exit /b 0
)

:launch
echo 正在启动原生桌面客户端 Chat Insight ...
start "" "%EXE%"
exit /b 0

:no_dotnet
echo 未找到 .NET 10 SDK，无法编译原生桌面客户端。
echo 请安装 .NET 10 SDK：winget install Microsoft.DotNet.SDK.10
echo 本次先回退到浏览器版...
call "%~dp0start-web.bat"
exit /b 0
