@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONUNBUFFERED=1

set "PY=python"
if exist ".venv\Scripts\python.exe" (
    set "PY=.venv\Scripts\python.exe"
) else if exist "..\.venv\Scripts\python.exe" (
    set "PY=..\.venv\Scripts\python.exe"
)

set "ARGS=%*"
if "%ARGS%"=="" set "ARGS=--bar --voice"

title JARVIS Live Telemetry
"%PY%" jarvis.py %ARGS%
if errorlevel 1 pause
