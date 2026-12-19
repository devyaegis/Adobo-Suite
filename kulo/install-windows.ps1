<#
Installs Kulo (formerly Adobo, and before that Folio) for the current Windows user (no admin needed):
  - builds Kulo.exe and copies it to %LOCALAPPDATA%\Programs\Kulo
  - adds Start Menu (and optional Desktop) shortcuts
  - adds Kulo to "Open with" for PDFs and other supported files
  - removes an older Adobo or Folio install, if there is one (settings are kept)

  .\install-windows.ps1              install or update
  .\install-windows.ps1 -Desktop     also put a shortcut on the Desktop
  .\install-windows.ps1 -Uninstall   remove Kulo (your PDFs and settings are left alone)
#>
param([switch]$Desktop, [switch]$Uninstall, [string]$InstallDir = "$env:LOCALAPPDATA\Programs\Kulo",
      [switch]$NoRegister)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$exts = ".pdf", ".xps", ".oxps", ".epub", ".cbz"
$programs = [Environment]::GetFolderPath("Programs")
$desktopDir = [Environment]::GetFolderPath("Desktop")
$startMenu = Join-Path $programs "Kulo.lnk"
$desktopLnk = Join-Path $desktopDir "Kulo.lnk"

$marker = ".kulo-install"   # written into every folder this script installs to: only those are ever deleted

function Wait-Closed([string]$Name) {
  # Never kills: asks the user to close a running copy (unsaved work), then checks again.
  while (Get-Process $Name -ErrorAction SilentlyContinue) {
    Write-Host "$Name is running. Close it (save your work first), then press Enter to continue, or type A to abort." -ForegroundColor Yellow
    $answer = Read-Host
    if ($answer -match '^\s*a') { Write-Host "Aborted: nothing was changed."; exit 1 }
  }
}

function Test-OurInstall([string]$Dir, [string]$Name) {
  # True if $Dir is safe to delete: made by this installer (marker), empty, or an install from before the
  # marker existed, in its default place with the app in it.
  if (-not (Test-Path -LiteralPath $Dir)) { return $true }
  if (-not (Test-Path -LiteralPath $Dir -PathType Container)) { return $false }
  if (Test-Path -LiteralPath (Join-Path $Dir $marker)) { return $true }
  if (-not (Get-ChildItem -LiteralPath $Dir -Force | Select-Object -First 1)) { return $true }
  $default = Join-Path "$env:LOCALAPPDATA\Programs" $Name
  return ([IO.Path]::GetFullPath($Dir).TrimEnd('\') -ieq [IO.Path]::GetFullPath($default).TrimEnd('\')) -and
         (Test-Path -LiteralPath (Join-Path $Dir "$Name.exe"))
}

function Remove-InstallDir([string]$Dir, [string]$Name) {
  if (-not (Test-Path -LiteralPath $Dir)) { return }
  if (-not (Test-OurInstall $Dir $Name)) {
    Write-Host "Not removing $Dir : it wasn't made by this installer (no $marker file in it) and isn't empty." -ForegroundColor Red
    Write-Host "Choose an empty or new folder with -InstallDir, or delete that folder yourself."
    exit 1
  }
  Remove-Item -LiteralPath $Dir -Recurse -Force
}

function Remove-App([string]$Name, [string]$Dir) {
  # Removes an installed copy named $Name (Kulo, or the old Adobo / Folio): files, shortcuts, "Open with".
  Wait-Closed $Name
  Remove-InstallDir $Dir $Name
  Remove-Item -Force (Join-Path $programs "$Name.lnk"), (Join-Path $desktopDir "$Name.lnk") -ErrorAction SilentlyContinue
  Remove-Item -Recurse -Force "HKCU:\Software\Classes\$Name.Document", "HKCU:\Software\Classes\Applications\$Name.exe" -ErrorAction SilentlyContinue
  foreach ($e in $exts) {
    Remove-ItemProperty -Path "HKCU:\Software\Classes\$e\OpenWithProgids" -Name "$Name.Document" -ErrorAction SilentlyContinue
  }
}

if ($Uninstall) {
  Remove-App "Kulo" $InstallDir
  Write-Host "Kulo removed."
  exit 0
}

# 0. Refuse a folder this installer didn't make (checked before the long build)
if (-not (Test-OurInstall $InstallDir "Kulo")) {
  Write-Host "Not installing into $InstallDir : the folder has other files in it (no $marker file)." -ForegroundColor Red
  Write-Host "Choose an empty or new folder with -InstallDir."
  exit 1
}

# 1. Python check
$py = Get-Command py -ErrorAction SilentlyContinue
if (-not $py) {
  Write-Host "Python 3 is needed to build Kulo. Install it with:" -ForegroundColor Yellow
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
    Write-Host "Removing the old $old install (now Kulo)..."
    Remove-App $old $oldDir
  }
}

# 4. Copy into place (a running copy must be closed first; only a folder this installer made is replaced)
Wait-Closed "Kulo"
Remove-InstallDir $InstallDir "Kulo"
New-Item -ItemType Directory -Force (Split-Path $InstallDir) | Out-Null
Copy-Item -Recurse "$PSScriptRoot\dist\Kulo" $InstallDir
Set-Content -LiteralPath (Join-Path $InstallDir $marker) -Value "Installed by Kulo's install-windows.ps1. This folder is removed on update/uninstall."
$exe = Join-Path $InstallDir "Kulo.exe"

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
    $s.Description = "Kulo PDF reader & editor"
    $s.Save()
  }

  # 6. "Open with" registration (per user)
  $cmd = "`"$exe`" `"%1`""
  New-Item -Force "HKCU:\Software\Classes\Kulo.Document\DefaultIcon" | Out-Null
  Set-ItemProperty "HKCU:\Software\Classes\Kulo.Document" -Name "(default)" -Value "PDF Document (Kulo)"
  Set-ItemProperty "HKCU:\Software\Classes\Kulo.Document\DefaultIcon" -Name "(default)" -Value "$exe,0"
  New-Item -Force "HKCU:\Software\Classes\Kulo.Document\shell\open\command" | Out-Null
  Set-ItemProperty "HKCU:\Software\Classes\Kulo.Document\shell\open\command" -Name "(default)" -Value $cmd
  New-Item -Force "HKCU:\Software\Classes\Applications\Kulo.exe\shell\open\command" | Out-Null
  Set-ItemProperty "HKCU:\Software\Classes\Applications\Kulo.exe\shell\open\command" -Name "(default)" -Value $cmd
  Set-ItemProperty "HKCU:\Software\Classes\Applications\Kulo.exe" -Name "FriendlyAppName" -Value "Kulo"
  New-Item -Force "HKCU:\Software\Classes\Applications\Kulo.exe\SupportedTypes" | Out-Null
  foreach ($e in $exts) {
    Set-ItemProperty "HKCU:\Software\Classes\Applications\Kulo.exe\SupportedTypes" -Name $e -Value ""
    New-Item -Force "HKCU:\Software\Classes\$e\OpenWithProgids" | Out-Null
    Set-ItemProperty "HKCU:\Software\Classes\$e\OpenWithProgids" -Name "Kulo.Document" -Value ""
  }
}

Write-Host ""
Write-Host "Kulo installed to $InstallDir" -ForegroundColor Green
Write-Host "Start it from the Start Menu (search 'Kulo')."
Write-Host "To make it your default PDF app: right-click any PDF > Open with > Choose another app > Kulo > Always."
