@echo off
rem Adobo Write: research word processor
set ROOT=%~dp0
cd /d "%ROOT%adobo-write"
start "" "%ROOT%.venv\Scripts\pythonw.exe" -m verity %*
