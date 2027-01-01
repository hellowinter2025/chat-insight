@echo off
chcp 65001 >nul
echo ========================================
echo 聊天记录分析系统（浏览器版）启动器
echo ========================================
echo.

cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" set "PATH=%CD%\.venv\Scripts;%PATH%"
where python >nul 2>&1
if %errorlevel% neq 0 (
    echo 错误: 未找到 Python 环境，请先安装 Python 3.10+ 并加入 PATH
    pause
    exit /b 1
)

echo 正在启动聊天记录分析系统...
echo 启动后访问地址: http://127.0.0.1:5000
echo 若已有实例在运行，将直接打开已有页面而不会重复启动。
echo 按 Ctrl+C 可停止服务
echo.

python main.py
if errorlevel 1 pause
