@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
echo Switch to Path of Exile 2 within 15 seconds. F8 stops the test.
".venv\Scripts\python.exe" -X utf8 -u -m heartwell.cli --live --resume-batch
pause
