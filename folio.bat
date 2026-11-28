@echo off
set ROOT=%~dp0
cd /d "%ROOT%folio"
start "" "%ROOT%.venv\Scripts\pythonw.exe" -m folio %*
