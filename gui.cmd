@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run install.ps1 first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -X utf8 -m heartwell.gui
if errorlevel 1 pause
