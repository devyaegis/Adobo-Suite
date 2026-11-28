# Sets up all three apps in one virtual environment (.venv).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
git submodule update --init --recursive
if (-not (Test-Path .venv)) { python -m venv .venv }
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\pip install -e .\folio
# Verity's requirements, minus the Folio line (installed above from the local checkout)
Get-Content verity\requirements.txt | Where-Object { $_ -notmatch '^\s*folio\b' } | Set-Content -Encoding utf8 .venv\verity-reqs.txt
.venv\Scripts\pip install -r .venv\verity-reqs.txt
.venv\Scripts\python sync_sourcenote.py
Write-Host "`nDone. Start with write.bat, folio.bat or note.bat. For AI features: install Ollama, then 'ollama pull llama3.2'."
