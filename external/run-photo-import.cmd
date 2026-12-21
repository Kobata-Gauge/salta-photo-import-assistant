@echo off
setlocal
set "APP=%~dp0..\tmp\photo-import-0.0.5"
if not exist "%APP%\runtime\pythonw.exe" (
    echo Build the application with build-photo-import.ps1 first.
    pause
    exit /b 1
)
start "" "%APP%\runtime\pythonw.exe" -s -X utf8 "%APP%\app\salta_dial_workbench.py" --window %*
