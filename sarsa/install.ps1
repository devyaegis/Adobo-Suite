# Windows setup: creates .venv and installs Sarsa (Flask, Markdown).
#   .\install.ps1              Sarsa only
#   .\install.ps1 -WithTools   Sarsa plus the Adobo tools in tools\: Kulo (read), Hain (write), Gisa (AI notes),
#                              so a skill's Workspace can open its files in them. Run it again to update them.
param([switch]$WithTools)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv)) { python -m venv .venv }
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\pip install -r requirements.txt
if ($WithTools) {
  New-Item -ItemType Directory -Force tools | Out-Null
  foreach ($repo in "Kulo", "Hain", "Gisa") {
    if (Test-Path "tools\$repo\.git") { Write-Host "==> Updating $repo"; git -C "tools\$repo" pull --ff-only }
    else { Write-Host "==> Downloading $repo"; git clone "https://github.com/devyaegis/$repo.git" "tools\$repo" }
  }
  $ErrorActionPreference = "Continue"     # pip warns on stderr when a package isn't installed
  .venv\Scripts\python -m pip uninstall -y -q pagbabasa folio adobo 2>&1 | Out-Null   # Kulo's old package names
  $ErrorActionPreference = "Stop"
  .venv\Scripts\pip install -e tools\Kulo
  Get-Content tools\Hain\requirements.txt | Where-Object { $_ -notmatch '^\s*(kulo|pagbabasa|adobo|folio)\b' } | Set-Content -Encoding utf8 .venv\hain-reqs.txt
  .venv\Scripts\pip install -r .venv\hain-reqs.txt
  .venv\Scripts\pip install -r tools\Gisa\requirements.txt
  Write-Host "Tools ready in tools\. For Gisa's AI: install Ollama (winget install Ollama.Ollama), then: ollama pull llama3.2"
}
Write-Host "Done. Start with run.bat"
