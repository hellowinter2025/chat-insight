@echo off
chcp 65001 >nul
echo 正在启动聊天记录分析系统...
python main.py
if errorlevel 1 pause
