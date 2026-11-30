# Windows setup for Hain on its own: creates .venv and installs Hain and Dahon (the suite's PDF reader, ../dahon).
# The suite's installer (..\install.ps1) sets up every app at once; you don't need this one then.
Set-Location $PSScriptRoot
python -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
if (Test-Path ..\dahon\pyproject.toml) { .venv\Scripts\python -m pip install -e ..\dahon }
else { Write-Host "Dahon (..\dahon) isn't next to Hain: reference PDFs won't show. Use the Adobo Suite's installer." }
.venv\Scripts\python -m pip install -r requirements.txt
Write-Host "Done. Start with run.bat"
