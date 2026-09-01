@echo off
setlocal
cd /d "%~dp0"

rem Prefer system Python (native tkinter window); otherwise use the bundled
rem embeddable Python (Edge app-mode window or default browser; same functions).
where pythonw >nul 2>nul
if not errorlevel 1 (
    start "" pythonw launcher.py
    exit /b 0
)
if exist "python\pythonw.exe" (
    start "" "python\pythonw.exe" launcher.py
    exit /b 0
)
if exist "python\python.exe" (
    start "" "python\python.exe" launcher.py
    exit /b 0
)
echo Python runtime not found inside the zip. Please re-download the zip from GitHub Releases.
pause
