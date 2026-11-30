@echo off
rem Sarsa: your learning hub. Opens in the browser; close this window to stop it.
rem Extra arguments go to sarsa, e.g.  sarsa.bat log statistics 40 "chapter 3"
set ROOT=%~dp0
cd /d "%ROOT%sarsa"
"%ROOT%.venv\Scripts\python.exe" -m sarsa %*
