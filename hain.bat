@echo off
rem Hain: research word processor
set ROOT=%~dp0
cd /d "%ROOT%hain"
start "" "%ROOT%.venv\Scripts\pythonw.exe" -m hain %*
