@echo off
rem Opens Sarsa on this vault. Extra arguments go to Sarsa, e.g.  start.bat log adobo 30 "first session"
set VAULT=%~dp0
set ADOBO=
if exist "%VAULT%.starter\adobo-path" set /p ADOBO=<"%VAULT%.starter\adobo-path"
if not exist "%ADOBO%\.venv\Scripts\python.exe" (
  echo Run setup.ps1 first:  powershell -ExecutionPolicy Bypass -File setup.ps1
  pause
  exit /b 1
)
set SARSA_HOME=%VAULT%Sarsa
call "%ADOBO%\sarsa.bat" %*
