@echo off
REM Launch RADHA GPT as a desktop app window.
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "scripts\radha_desktop.py" %*
) else (
    start "" "pythonw" "scripts\radha_desktop.py" %*
)
