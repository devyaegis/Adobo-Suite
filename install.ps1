# Adobo Suite: sets up Sarsa, Kulo, Hain and Gisa in one virtual environment (.venv). Run it again to update.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$Venv = Join-Path $PSScriptRoot ".venv"
$Py = Join-Path $Venv "Scripts\python.exe"

function Invoke-Step([string]$What, [scriptblock]$Cmd) {
    & $Cmd
    if ($LASTEXITCODE -ne 0) { Write-Host "`nFailed: $What (exit code $LASTEXITCODE). Nothing else was changed."; exit $LASTEXITCODE }
}

# A .venv made in another folder (the suite was moved or renamed) has old paths baked in: start it fresh.
$cfg = Join-Path $Venv "pyvenv.cfg"
if ((Test-Path $cfg) -and ((Get-Content $cfg -Raw) -match '(?m)^command = .*-m venv (.+?)\s*$') -and
    ([IO.Path]::GetFullPath($Matches[1]) -ne [IO.Path]::GetFullPath($Venv))) {
    Write-Host "==> The suite folder moved; rebuilding .venv"
    Remove-Item -Recurse -Force $Venv
}
if (-not (Test-Path $Py)) { Invoke-Step "create .venv" { python -m venv .venv } }
Invoke-Step "update pip" { & $Py -m pip install --upgrade pip }
# Kulo's package used to be called "pagbabasa", "adobo" and "folio"; drop an old install so the new path is used
$ErrorActionPreference = "Continue"     # pip warns on stderr when a package isn't installed
& $Py -m pip uninstall -y -q pagbabasa folio adobo 2>&1 | Out-Null
$ErrorActionPreference = "Stop"
Invoke-Step "install Dahon" { & $Py -m pip install -e .\dahon }
Invoke-Step "install Kulo" { & $Py -m pip install -e .\kulo }
# Hain's requirements, minus the Kulo line (installed above from this folder)
Get-Content hain\requirements.txt | Where-Object { $_ -notmatch '^\s*(kulo|pagbabasa|adobo|folio)\b' } | Set-Content -Encoding utf8 .venv\write-reqs.txt
Invoke-Step "install Hain's requirements" { & $Py -m pip install -r .venv\write-reqs.txt }
Invoke-Step "install Sarsa's requirements" { & $Py -m pip install -r sarsa\requirements.txt }
Invoke-Step "install Gisa's requirements" { & $Py -m pip install -r gisa\requirements.txt }
Invoke-Step "check shared files" { & $Py sync_sourcenote.py }
# Text recognition for scanned PDFs (Gisa, Kulo) uses the Tesseract program
$tess = & $Py -c "import dahon.ocr as o; print(o.tesseract() or '')"
if (-not $tess) {
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Write-Host "==> Installing Tesseract (text recognition for scanned PDFs)"
        winget install -e --id UB-Mannheim.TesseractOCR --silent --accept-package-agreements --accept-source-agreements
        if ($LASTEXITCODE -ne 0) { Write-Host "   Tesseract didn't install; scanned PDFs can't be read until it is: winget install UB-Mannheim.TesseractOCR" }
    } else {
        Write-Host "Scanned PDFs need Tesseract: install it from https://github.com/UB-Mannheim/tesseract/wiki"
    }
}
# Start menu "Adobo Suite" + a Sarsa desktop shortcut (skip with -NoShortcuts)
if ($args -notcontains "-NoShortcuts") {
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "make-shortcuts.ps1")
}
Write-Host "`nDone. Open Sarsa, Kulo or Hain from the Start menu (Adobo Suite), or with sarsa.bat, kulo.bat, hain.bat and gisa.bat here. For AI features: install Ollama, then 'ollama pull llama3.2'."
