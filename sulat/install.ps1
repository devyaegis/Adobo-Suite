# Windows setup: creates .venv and installs Sulat + Pagbabasa (uses ../pagbabasa if present).
Set-Location $PSScriptRoot
python -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\pip uninstall -y adobo folio 2>$null   # Pagbabasa's package used to be called adobo, and before that folio
if (Test-Path ..\pagbabasa\pyproject.toml) { .venv\Scripts\pip install -e ..\pagbabasa }
elseif (Test-Path ..\folio\pyproject.toml) { .venv\Scripts\pip install -e ..\folio }
.venv\Scripts\pip install -r requirements.txt
Write-Host "Done. Start with run.bat"
