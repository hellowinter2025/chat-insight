@echo off
setlocal
"%~dp0runtime\python.exe" -B -W ignore::SyntaxWarning:jieba -X utf8 "%~dp0backend\cli.py" %*
exit /b %errorlevel%
