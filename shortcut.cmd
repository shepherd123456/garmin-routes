@echo off
rem Double-click once: puts a "Garmin trasy" icon on the desktop.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" -Shortcut
pause
