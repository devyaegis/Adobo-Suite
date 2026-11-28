@echo off
set ROOT=%~dp0
cd /d "%ROOT%verity"
start "" "%ROOT%.venv\Scripts\pythonw.exe" -m verity %*
