@echo off
rem Pagbabasa: PDF reader and editor
set ROOT=%~dp0
cd /d "%ROOT%pagbabasa"
start "" "%ROOT%.venv\Scripts\pythonw.exe" -m pagbabasa %*
