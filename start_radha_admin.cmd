@echo off
REM Ask Windows for administrator rights, then restart RADHA GPT elevated.
REM The UAC prompt is the only way this runs as admin: nothing elevates silently.
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "Start-Process -FilePath '%~dp0.venv\Scripts\pythonw.exe' -ArgumentList '%~dp0scripts\radha_desktop.py','--takeover' -WorkingDirectory '%~dp0' -Verb RunAs"
