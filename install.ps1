# Adobo: sets up Sarsa, Kulo, Hain and Gisa in one virtual environment (.venv).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
git submodule sync
git submodule update --init --recursive
if (-not (Test-Path .venv)) { python -m venv .venv }
.venv\Scripts\python -m pip install --upgrade pip
# Kulo's package used to be called "adobo", and before that "folio"; drop the old install so the new path is used
$ErrorActionPreference = "Continue"     # pip warns on stderr when a package isn't installed
.venv\Scripts\python -m pip uninstall -y -q pagbabasa folio adobo 2>&1 | Out-Null
$ErrorActionPreference = "Stop"
.venv\Scripts\pip install -e .\kulo
# Hain's requirements, minus the Kulo line (installed above from the local checkout)
Get-Content hain\requirements.txt | Where-Object { $_ -notmatch '^\s*(kulo|pagbabasa|adobo|folio)\b' } | Set-Content -Encoding utf8 .venv\write-reqs.txt
.venv\Scripts\pip install -r .venv\write-reqs.txt
.venv\Scripts\pip install -r sarsa\requirements.txt
.venv\Scripts\python sync_sourcenote.py
Write-Host "`nDone. Start with sarsa.bat (Sarsa, your learning hub), hain.bat (Hain), kulo.bat (Kulo) or gisa.bat (Gisa). For AI features: install Ollama, then 'ollama pull llama3.2'."
