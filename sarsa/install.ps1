# Windows setup for Sarsa on its own: creates .venv here and installs Sarsa (Flask, Markdown).
#   .\install.ps1              Sarsa only
#   .\install.ps1 -WithTools   Sarsa plus the other Adobo Suite apps next to it (..\kulo, ..\hain, ..\gisa), so a
#                              skill's Workspace can open its files in them.
# The suite's own installer (..\install.ps1) sets up every app at once; you don't need this one then.
param([switch]$WithTools)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv)) { python -m venv .venv }
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\pip install -r requirements.txt
if ($WithTools) {
  $ErrorActionPreference = "Continue"     # pip warns on stderr when a package isn't installed
  .venv\Scripts\python -m pip uninstall -y -q pagbabasa folio adobo 2>&1 | Out-Null   # Kulo's old package names
  $ErrorActionPreference = "Stop"
  .venv\Scripts\pip install -e ..\dahon -e ..\kulo   # Dahon: the PDF engine Kulo, Hain and Gisa run on
  Get-Content ..\hain\requirements.txt | Where-Object { $_ -notmatch '^\s*(kulo|pagbabasa|adobo|folio)\b' } | Set-Content -Encoding utf8 .venv\hain-reqs.txt
  .venv\Scripts\pip install -r .venv\hain-reqs.txt
  .venv\Scripts\pip install -r ..\gisa\requirements.txt
  Write-Host "Kulo, Hain and Gisa ready. For Gisa's AI: install Ollama (winget install Ollama.Ollama), then: ollama pull llama3.2"
}
Write-Host "Done. Start with run.bat"
