@echo off
setlocal
cd /d "%~dp0"

echo [Multiviewer] Startup helper
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [Setup] Creating virtual environment...
    py -3 -m venv .venv
    if errorlevel 1 (
        echo [Setup] 'py -3' failed, trying 'python'...
        python -m venv .venv
        if errorlevel 1 goto :fail
    )
)

echo [Setup] Syncing dependencies...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto :fail
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :fail

echo [Run] Launching Multiviewer...
".venv\Scripts\python.exe" run.py
goto :eof

:fail
echo.
echo [Error] Setup failed. Install Python 3.11+ and try again.
pause
exit /b 1
