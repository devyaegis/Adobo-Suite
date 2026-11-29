@echo off
rem Isip: your learning hub. Opens in the browser; close this window to stop it.
rem Extra arguments go to isip, e.g.  isip.bat log statistics 40 "chapter 3"
set ROOT=%~dp0
cd /d "%ROOT%isip"
"%ROOT%.venv\Scripts\python.exe" -m isip %*
