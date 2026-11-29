# Windows setup: creates .venv and installs Isip's two dependencies (Flask, Markdown).
Set-Location $PSScriptRoot
python -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\pip install -r requirements.txt
Write-Host "Done. Start with run.bat"
