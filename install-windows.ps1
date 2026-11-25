<#
Installs Folio for the current Windows user (no admin needed):
  - builds Folio.exe and copies it to %LOCALAPPDATA%\Programs\Folio
  - adds Start Menu (and optional Desktop) shortcuts
  - adds Folio to "Open with" for PDFs and other supported files

  .\install-windows.ps1              install or update
  .\install-windows.ps1 -Desktop     also put a shortcut on the Desktop
  .\install-windows.ps1 -Uninstall   remove Folio (your PDFs and settings are left alone)
#>
param([switch]$Desktop, [switch]$Uninstall, [string]$InstallDir = "$env:LOCALAPPDATA\Programs\Folio",
      [switch]$NoRegister)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$startMenu = Join-Path ([Environment]::GetFolderPath("Programs")) "Folio.lnk"
$desktopLnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "Folio.lnk"
$exts = ".pdf", ".xps", ".oxps", ".epub", ".cbz"

if ($Uninstall) {
  Get-Process Folio -ErrorAction SilentlyContinue | Stop-Process -Force
  Remove-Item -Recurse -Force $InstallDir -ErrorAction SilentlyContinue
  Remove-Item -Force $startMenu, $desktopLnk -ErrorAction SilentlyContinue
  Remove-Item -Recurse -Force "HKCU:\Software\Classes\Folio.Document", "HKCU:\Software\Classes\Applications\Folio.exe" -ErrorAction SilentlyContinue
  foreach ($e in $exts) {
    Remove-ItemProperty -Path "HKCU:\Software\Classes\$e\OpenWithProgids" -Name "Folio.Document" -ErrorAction SilentlyContinue
  }
  Write-Host "Folio removed."
  exit 0
}

# 1. Python check
$py = Get-Command py -ErrorAction SilentlyContinue
if (-not $py) {
  Write-Host "Python 3 is needed to build Folio. Install it with:" -ForegroundColor Yellow
  Write-Host "  winget install Python.Python.3.12"
  Write-Host "then open a new PowerShell window and run this script again."
  exit 1
}

# 2. Build
& "$PSScriptRoot\build-windows.ps1"

# 3. Copy into place (close a running copy first)
Get-Process Folio -ErrorAction SilentlyContinue | Stop-Process -Force
if (Test-Path $InstallDir) { Remove-Item -Recurse -Force $InstallDir }
New-Item -ItemType Directory -Force (Split-Path $InstallDir) | Out-Null
Copy-Item -Recurse "$PSScriptRoot\dist\Folio" $InstallDir
$exe = Join-Path $InstallDir "Folio.exe"

if (-not $NoRegister) {
  # 4. Shortcuts
  $shell = New-Object -ComObject WScript.Shell
  $targets = @($startMenu)
  if ($Desktop) { $targets += $desktopLnk }
  foreach ($lnk in $targets) {
    $s = $shell.CreateShortcut($lnk)
    $s.TargetPath = $exe
    $s.WorkingDirectory = $InstallDir
    $s.IconLocation = "$exe,0"
    $s.Description = "Folio PDF reader & editor"
    $s.Save()
  }

  # 5. "Open with" registration (per user)
  $cmd = "`"$exe`" `"%1`""
  New-Item -Force "HKCU:\Software\Classes\Folio.Document\DefaultIcon" | Out-Null
  Set-ItemProperty "HKCU:\Software\Classes\Folio.Document" -Name "(default)" -Value "PDF Document (Folio)"
  Set-ItemProperty "HKCU:\Software\Classes\Folio.Document\DefaultIcon" -Name "(default)" -Value "$exe,0"
  New-Item -Force "HKCU:\Software\Classes\Folio.Document\shell\open\command" | Out-Null
  Set-ItemProperty "HKCU:\Software\Classes\Folio.Document\shell\open\command" -Name "(default)" -Value $cmd
  New-Item -Force "HKCU:\Software\Classes\Applications\Folio.exe\shell\open\command" | Out-Null
  Set-ItemProperty "HKCU:\Software\Classes\Applications\Folio.exe\shell\open\command" -Name "(default)" -Value $cmd
  Set-ItemProperty "HKCU:\Software\Classes\Applications\Folio.exe" -Name "FriendlyAppName" -Value "Folio"
  New-Item -Force "HKCU:\Software\Classes\Applications\Folio.exe\SupportedTypes" | Out-Null
  foreach ($e in $exts) {
    Set-ItemProperty "HKCU:\Software\Classes\Applications\Folio.exe\SupportedTypes" -Name $e -Value ""
    New-Item -Force "HKCU:\Software\Classes\$e\OpenWithProgids" | Out-Null
    Set-ItemProperty "HKCU:\Software\Classes\$e\OpenWithProgids" -Name "Folio.Document" -Value ""
  }
}

Write-Host ""
Write-Host "Folio installed to $InstallDir" -ForegroundColor Green
Write-Host "Start it from the Start Menu (search 'Folio')."
Write-Host "To make it your default PDF app: right-click any PDF > Open with > Choose another app > Folio > Always."
