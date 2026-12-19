@echo off
rem Start Sarsa and open it in the browser (http://127.0.0.1:5077). Extra arguments go to sarsa, e.g. run.bat log rust 30
cd /d "%~dp0"
if exist .venv\Scripts\python.exe (.venv\Scripts\python.exe -m sarsa %*) else (python -m sarsa %*)
