@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo.
echo   一球不落 - 推送站点改动到 GitHub Pages
echo   （只推站点产物，不碰战报/latest.json/report.html）
echo.
python scripts\site_push.py
echo.
pause
