# Adobo: sets up Isip, Pagbabasa, Sulat and Gisa in one virtual environment (.venv).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
git submodule sync
git submodule update --init --recursive
if (-not (Test-Path .venv)) { python -m venv .venv }
.venv\Scripts\python -m pip install --upgrade pip
# Pagbabasa's package used to be called "adobo", and before that "folio"; drop the old install so the new path is used
$ErrorActionPreference = "Continue"     # pip warns on stderr when a package isn't installed
.venv\Scripts\python -m pip uninstall -y -q folio adobo 2>&1 | Out-Null
$ErrorActionPreference = "Stop"
.venv\Scripts\pip install -e .\pagbabasa
# Sulat's requirements, minus the Pagbabasa line (installed above from the local checkout)
Get-Content sulat\requirements.txt | Where-Object { $_ -notmatch '^\s*(pagbabasa|adobo|folio)\b' } | Set-Content -Encoding utf8 .venv\write-reqs.txt
.venv\Scripts\pip install -r .venv\write-reqs.txt
.venv\Scripts\pip install -r isip\requirements.txt
.venv\Scripts\python sync_sourcenote.py
Write-Host "`nDone. Start with isip.bat (Isip, your learning hub), sulat.bat (Sulat), pagbabasa.bat (Pagbabasa) or gisa.bat (Gisa). For AI features: install Ollama, then 'ollama pull llama3.2'."
