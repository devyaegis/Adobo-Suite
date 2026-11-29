@echo off
rem Start Isip and open it in the browser (http://127.0.0.1:5077). Extra arguments go to isip, e.g. run.bat log rust 30
cd /d "%~dp0"
if exist .venv\Scripts\python.exe (.venv\Scripts\python.exe -m isip %*) else (python -m isip %*)
