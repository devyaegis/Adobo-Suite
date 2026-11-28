@echo off
rem Adobo: PDF reader and editor
set ROOT=%~dp0
cd /d "%ROOT%adobo"
start "" "%ROOT%.venv\Scripts\pythonw.exe" -m folio %*
