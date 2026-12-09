@echo off
setlocal
set "PYTHONUTF8=1"
set "PYTHON=%~dp0analog-gauge-reader\.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
    echo Missing Python environment: "%PYTHON%"
    pause
    exit /b 1
)
"%PYTHON%" "%~dp0salta_dial_workbench.py" %*
if errorlevel 1 (
    pause
    exit /b 1
)
