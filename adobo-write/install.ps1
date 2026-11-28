# Windows setup: creates .venv and installs Adobo Write + Adobo (uses ../adobo if present).
Set-Location $PSScriptRoot
python -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\pip uninstall -y folio 2>$null   # Adobo's package used to be called folio
if (Test-Path ..\adobo\pyproject.toml) { .venv\Scripts\pip install -e ..\adobo }
elseif (Test-Path ..\folio\pyproject.toml) { .venv\Scripts\pip install -e ..\folio }
.venv\Scripts\pip install -r requirements.txt
Write-Host "Done. Start with run.bat"
