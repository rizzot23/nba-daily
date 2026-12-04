@echo off
chcp 65001 >nul
cd /d "%~dp0"
python scripts\site_build.py %*
echo.
if exist "site\index.html" start "" "site\index.html"
echo.
pause
