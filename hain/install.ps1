# Windows setup: creates .venv and installs Hain + Kulo (uses ../kulo if present).
Set-Location $PSScriptRoot
python -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\pip uninstall -y pagbabasa adobo folio 2>$null   # Kulo's package used to be called adobo, and before that folio
if (Test-Path ..\kulo\pyproject.toml) { .venv\Scripts\pip install -e ..\kulo }
if (Test-Path ..\dahon\pyproject.toml) { .venv\Scripts\python -m pip install -e ..\dahon }
elseif (Test-Path ..\folio\pyproject.toml) { .venv\Scripts\pip install -e ..\folio }
.venv\Scripts\pip install -r requirements.txt
Write-Host "Done. Start with run.bat"
