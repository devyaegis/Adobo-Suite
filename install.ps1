# Windows setup: creates .venv and installs Verity + Folio (uses ../folio if present).
Set-Location $PSScriptRoot
python -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
if (Test-Path ..\folio\pyproject.toml) { .venv\Scripts\pip install -e ..\folio }
.venv\Scripts\pip install -r requirements.txt
Write-Host "Done. Start with run.bat"
