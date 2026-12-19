# Builds a standalone Kulo.exe in dist\Kulo\ (the target PC doesn't need Python).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv\Scripts\python.exe)) { py -3 -m venv .venv }
.venv\Scripts\python -m pip install --quiet --upgrade pip
.venv\Scripts\python -m pip install --quiet -r requirements.txt pyinstaller
.venv\Scripts\python tools_make_icon.py build\kulo.ico
# Kulo.spec holds every PyInstaller option (data files, hidden imports, excluded modules): edit it, not this script
.venv\Scripts\pyinstaller --noconfirm --clean Kulo.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
# Drop parts Kulo never uses (Qt's software OpenGL)
$int = "dist\Kulo\_internal"
Remove-Item -Recurse -Force "$int\PySide6\opengl32sw.dll" -ErrorAction SilentlyContinue
Write-Host "`nBuilt: $PSScriptRoot\dist\Kulo\Kulo.exe"
