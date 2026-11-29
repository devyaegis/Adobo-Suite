# Windows setup: creates .venv and installs Isip (Flask, Markdown).
#   .\install.ps1              Isip only
#   .\install.ps1 -WithTools   Isip plus the Adobo tools in tools\: Pagbabasa (read), Sulat (write), Gisa (AI notes),
#                              so a skill's Workspace can open its files in them. Run it again to update them.
param([switch]$WithTools)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv)) { python -m venv .venv }
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\pip install -r requirements.txt
if ($WithTools) {
  New-Item -ItemType Directory -Force tools | Out-Null
  foreach ($repo in "Pagbabasa", "Sulat", "Gisa") {
    if (Test-Path "tools\$repo\.git") { Write-Host "==> Updating $repo"; git -C "tools\$repo" pull --ff-only }
    else { Write-Host "==> Downloading $repo"; git clone "https://github.com/devyaegis/$repo.git" "tools\$repo" }
  }
  $ErrorActionPreference = "Continue"     # pip warns on stderr when a package isn't installed
  .venv\Scripts\python -m pip uninstall -y -q folio adobo 2>&1 | Out-Null   # Pagbabasa's old package names
  $ErrorActionPreference = "Stop"
  .venv\Scripts\pip install -e tools\Pagbabasa
  Get-Content tools\Sulat\requirements.txt | Where-Object { $_ -notmatch '^\s*(pagbabasa|adobo|folio)\b' } | Set-Content -Encoding utf8 .venv\sulat-reqs.txt
  .venv\Scripts\pip install -r .venv\sulat-reqs.txt
  .venv\Scripts\pip install -r tools\Gisa\requirements.txt
  Write-Host "Tools ready in tools\. For Gisa's AI: install Ollama (winget install Ollama.Ollama), then: ollama pull llama3.2"
}
Write-Host "Done. Start with run.bat"
