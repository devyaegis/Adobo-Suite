@echo off
rem Sulat: research word processor
set ROOT=%~dp0
cd /d "%ROOT%sulat"
start "" "%ROOT%.venv\Scripts\pythonw.exe" -m sulat %*
