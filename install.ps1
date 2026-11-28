# Adobo Learn: sets up Adobo, Adobo Write and Gisa in one virtual environment (.venv).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
git submodule sync
git submodule update --init --recursive
if (-not (Test-Path .venv)) { python -m venv .venv }
.venv\Scripts\python -m pip install --upgrade pip
# Adobo's package used to be called "folio"; drop the old install so the new path is used
$ErrorActionPreference = "Continue"     # pip warns on stderr when a package isn't installed
.venv\Scripts\python -m pip uninstall -y -q folio adobo 2>&1 | Out-Null
$ErrorActionPreference = "Stop"
.venv\Scripts\pip install -e .\adobo
# Adobo Write's requirements, minus the Adobo line (installed above from the local checkout)
Get-Content adobo-write\requirements.txt | Where-Object { $_ -notmatch '^\s*(adobo|folio)\b' } | Set-Content -Encoding utf8 .venv\write-reqs.txt
.venv\Scripts\pip install -r .venv\write-reqs.txt
.venv\Scripts\python sync_sourcenote.py
Write-Host "`nDone. Start with write.bat (Adobo Write), adobo.bat (Adobo) or gisa.bat (Gisa). For AI features: install Ollama, then 'ollama pull llama3.2'."
