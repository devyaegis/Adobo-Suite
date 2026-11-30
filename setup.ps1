# Adobo Starter (Windows): installs the Adobo apps and connects them to this vault.
#   powershell -ExecutionPolicy Bypass -File setup.ps1                     install into .adobo\ inside this vault
#   $env:ADOBO_DIR = "$HOME\Adobo"; powershell -ExecutionPolicy Bypass -File setup.ps1   use Adobo somewhere else
# Run it again any time to update the apps. Needs: Git and Python 3.10+ (python.org, "Add to PATH" ticked).
$ErrorActionPreference = "Stop"
$Vault = $PSScriptRoot
$Adobo = if ($env:ADOBO_DIR) { $env:ADOBO_DIR } else { Join-Path $Vault ".adobo" }
$Repo = if ($env:ADOBO_REPO) { $env:ADOBO_REPO } else { "https://github.com/devyaegis/Adobo.git" }

foreach ($cmd in "git", "python") {
    if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) { Write-Host "Please install $cmd first."; exit 1 }
}

if (Test-Path (Join-Path $Adobo ".git")) {
    Write-Host "==> Updating Adobo in $Adobo"
    git -C $Adobo pull --ff-only
} else {
    Write-Host "==> Downloading Adobo into $Adobo"
    git clone --recurse-submodules $Repo $Adobo
}
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $Adobo "install.ps1")

New-Item -ItemType Directory -Force (Join-Path $Vault ".starter") | Out-Null
[IO.File]::WriteAllText((Join-Path $Vault ".starter\adobo-path"), $Adobo)   # no BOM: start.bat reads it
& (Join-Path $Adobo ".venv\Scripts\python.exe") (Join-Path $Vault ".starter\connect.py") $Vault $Adobo
Write-Host "`nAll set. Start Isip with start.bat and open this folder as a vault in Obsidian."
