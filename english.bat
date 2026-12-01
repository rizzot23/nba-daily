@echo off
chcp 65001 >nul
cd /d "%~dp0"
python scripts\english_auto.py %*
echo.
pause
