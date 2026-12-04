@echo off
chcp 65001 >nul
cd /d "%~dp0"
python scripts\toutiao_export.py %*
echo.
pause
