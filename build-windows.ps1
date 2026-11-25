# Builds a standalone Folio.exe in dist\Folio\ (no Python needed on the target PC).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv\Scripts\python.exe)) { py -3 -m venv .venv }
.venv\Scripts\python -m pip install -r requirements.txt pyinstaller
.venv\Scripts\pyinstaller --noconfirm --windowed --name Folio `
  --add-data "folio\icon.svg;folio" `
  --collect-submodules pymupdf `
  folio\__main__.py
Write-Host "`nBuilt: $PSScriptRoot\dist\Folio\Folio.exe"
Write-Host "To make it your default PDF app: right-click a PDF > Open with > Choose another app > Browse to Folio.exe > Always."
