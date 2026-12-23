@echo off
setlocal
set "PYEXE=%~dp0..\tmp\photo-import-0.0.6\runtime\python.exe"
if not exist "%PYEXE%" set "PYEXE=%~dp0..\runtime\python.exe"
if not exist "%PYEXE%" set "PYEXE=%LOCALAPPDATA%\Programs\SaltaPhotoImport\runtime\python.exe"
if not exist "%PYEXE%" (
  echo Salta Photo Import v0.0.6 runtime is missing.
  pause
  exit /b 1
)
"%PYEXE%" -s -X utf8 "%~dp0server.py" %*
if errorlevel 1 pause
