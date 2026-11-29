<#
Installs Pagbabasa (formerly Adobo, and before that Folio) for the current Windows user (no admin needed):
  - builds Pagbabasa.exe and copies it to %LOCALAPPDATA%\Programs\Pagbabasa
  - adds Start Menu (and optional Desktop) shortcuts
  - adds Pagbabasa to "Open with" for PDFs and other supported files
  - removes an older Adobo or Folio install, if there is one (settings are kept)

  .\install-windows.ps1              install or update
  .\install-windows.ps1 -Desktop     also put a shortcut on the Desktop
  .\install-windows.ps1 -Uninstall   remove Pagbabasa (your PDFs and settings are left alone)
#>
param([switch]$Desktop, [switch]$Uninstall, [string]$InstallDir = "$env:LOCALAPPDATA\Programs\Pagbabasa",
      [switch]$NoRegister)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$exts = ".pdf", ".xps", ".oxps", ".epub", ".cbz"
$programs = [Environment]::GetFolderPath("Programs")
$desktopDir = [Environment]::GetFolderPath("Desktop")
$startMenu = Join-Path $programs "Pagbabasa.lnk"
$desktopLnk = Join-Path $desktopDir "Pagbabasa.lnk"

function Remove-App([string]$Name, [string]$Dir) {
  # Removes an installed copy named $Name (Pagbabasa, or the old Adobo / Folio): files, shortcuts, "Open with".
  Get-Process $Name -ErrorAction SilentlyContinue | Stop-Process -Force
  Remove-Item -Recurse -Force $Dir -ErrorAction SilentlyContinue
  Remove-Item -Force (Join-Path $programs "$Name.lnk"), (Join-Path $desktopDir "$Name.lnk") -ErrorAction SilentlyContinue
  Remove-Item -Recurse -Force "HKCU:\Software\Classes\$Name.Document", "HKCU:\Software\Classes\Applications\$Name.exe" -ErrorAction SilentlyContinue
  foreach ($e in $exts) {
    Remove-ItemProperty -Path "HKCU:\Software\Classes\$e\OpenWithProgids" -Name "$Name.Document" -ErrorAction SilentlyContinue
  }
}

if ($Uninstall) {
  Remove-App "Pagbabasa" $InstallDir
  Write-Host "Pagbabasa removed."
  exit 0
}

# 1. Python check
$py = Get-Command py -ErrorAction SilentlyContinue
if (-not $py) {
  Write-Host "Python 3 is needed to build Pagbabasa. Install it with:" -ForegroundColor Yellow
  Write-Host "  winget install Python.Python.3.12"
  Write-Host "then open a new PowerShell window and run this script again."
  exit 1
}

# 2. Build
& "$PSScriptRoot\build-windows.ps1"

# 3. The app used to be called Adobo, and before that Folio: remove those installs so there is only one
foreach ($old in "Adobo", "Folio") {
  $oldDir = "$env:LOCALAPPDATA\Programs\$old"
  if (Test-Path $oldDir) {
    Write-Host "Removing the old $old install (now Pagbabasa)..."
    Remove-App $old $oldDir
  }
}

# 4. Copy into place (close a running copy first)
Get-Process Pagbabasa -ErrorAction SilentlyContinue | Stop-Process -Force
if (Test-Path $InstallDir) { Remove-Item -Recurse -Force $InstallDir }
New-Item -ItemType Directory -Force (Split-Path $InstallDir) | Out-Null
Copy-Item -Recurse "$PSScriptRoot\dist\Pagbabasa" $InstallDir
$exe = Join-Path $InstallDir "Pagbabasa.exe"

if (-not $NoRegister) {
  # 5. Shortcuts
  $shell = New-Object -ComObject WScript.Shell
  $targets = @($startMenu)
  if ($Desktop) { $targets += $desktopLnk }
  foreach ($lnk in $targets) {
    $s = $shell.CreateShortcut($lnk)
    $s.TargetPath = $exe
    $s.WorkingDirectory = $InstallDir
    $s.IconLocation = "$exe,0"
    $s.Description = "Pagbabasa PDF reader & editor"
    $s.Save()
  }

  # 6. "Open with" registration (per user)
  $cmd = "`"$exe`" `"%1`""
  New-Item -Force "HKCU:\Software\Classes\Pagbabasa.Document\DefaultIcon" | Out-Null
  Set-ItemProperty "HKCU:\Software\Classes\Pagbabasa.Document" -Name "(default)" -Value "PDF Document (Pagbabasa)"
  Set-ItemProperty "HKCU:\Software\Classes\Pagbabasa.Document\DefaultIcon" -Name "(default)" -Value "$exe,0"
  New-Item -Force "HKCU:\Software\Classes\Pagbabasa.Document\shell\open\command" | Out-Null
  Set-ItemProperty "HKCU:\Software\Classes\Pagbabasa.Document\shell\open\command" -Name "(default)" -Value $cmd
  New-Item -Force "HKCU:\Software\Classes\Applications\Pagbabasa.exe\shell\open\command" | Out-Null
  Set-ItemProperty "HKCU:\Software\Classes\Applications\Pagbabasa.exe\shell\open\command" -Name "(default)" -Value $cmd
  Set-ItemProperty "HKCU:\Software\Classes\Applications\Pagbabasa.exe" -Name "FriendlyAppName" -Value "Pagbabasa"
  New-Item -Force "HKCU:\Software\Classes\Applications\Pagbabasa.exe\SupportedTypes" | Out-Null
  foreach ($e in $exts) {
    Set-ItemProperty "HKCU:\Software\Classes\Applications\Pagbabasa.exe\SupportedTypes" -Name $e -Value ""
    New-Item -Force "HKCU:\Software\Classes\$e\OpenWithProgids" | Out-Null
    Set-ItemProperty "HKCU:\Software\Classes\$e\OpenWithProgids" -Name "Pagbabasa.Document" -Value ""
  }
}

Write-Host ""
Write-Host "Pagbabasa installed to $InstallDir" -ForegroundColor Green
Write-Host "Start it from the Start Menu (search 'Pagbabasa')."
Write-Host "To make it your default PDF app: right-click any PDF > Open with > Choose another app > Pagbabasa > Always."
