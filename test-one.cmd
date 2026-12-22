@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
echo Switch to Path of Exile 2 within 15 seconds. F8 stops the test.
".venv\Scripts\python.exe" -X utf8 -m heartwell.cli --live --prepared --limit 1
pause
