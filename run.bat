@echo off
rem Run Adobo (formerly Folio) from source (Windows). Creates the venv on first run.
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
  py -3 -m venv .venv
  .venv\Scripts\python -m pip install -r requirements.txt
)
start "" .venv\Scripts\pythonw.exe -m folio %*
