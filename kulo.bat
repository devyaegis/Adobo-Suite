@echo off
rem Kulo: PDF reader and editor
set ROOT=%~dp0
cd /d "%ROOT%kulo"
start "" "%ROOT%.venv\Scripts\pythonw.exe" -m kulo %*
