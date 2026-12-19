# Makes your own learning vault from Sahog and connects every Adobo Suite app to it.
#   powershell -ExecutionPolicy Bypass -File new-vault.ps1 "$HOME\Documents\My Learning"
# Run install.ps1 first. Then open the new folder in Obsidian (Open folder as vault) and start Sarsa with its start.bat.
param([Parameter(Mandatory = $true)][string]$Folder)
$ErrorActionPreference = "Stop"
$Suite = $PSScriptRoot
$Py = Join-Path $Suite ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { Write-Host "Install the suite first:  powershell -ExecutionPolicy Bypass -File install.ps1"; exit 1 }
if ((Test-Path $Folder) -and (Get-ChildItem -Force $Folder | Select-Object -First 1)) {
    Write-Host "$Folder already has files in it. Pick a new or empty folder."; exit 1
}
New-Item -ItemType Directory -Force $Folder | Out-Null
$Folder = (Resolve-Path $Folder).Path
Get-ChildItem -Force (Join-Path $Suite "sahog") | Copy-Item -Destination $Folder -Recurse -Force
New-Item -ItemType Directory -Force (Join-Path $Folder ".starter") | Out-Null
[IO.File]::WriteAllText((Join-Path $Folder ".starter\adobo-path"), $Suite)   # no BOM: start.bat reads it
git -C $Folder init -q -b main
& $Py (Join-Path $Folder ".starter\connect.py") $Folder $Suite
Write-Host "`nYour vault is ready: $Folder"
Write-Host "  1. Obsidian: Open folder as vault, then pick it."
Write-Host "  2. Start Sarsa: double-click start.bat in the vault (or run it from PowerShell)."
Write-Host "  3. Optional: make a private GitHub repo for it, then:  git -C `"$Folder`" remote add origin <its URL>"
Write-Host "     Sarsa's Sync button then keeps it backed up and shared between your computers."
