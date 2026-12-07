# Builds a standalone Kulo.exe in dist\Kulo\ (the target PC doesn't need Python).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv\Scripts\python.exe)) { py -3 -m venv .venv }
.venv\Scripts\python -m pip install --quiet --upgrade pip
.venv\Scripts\python -m pip install --quiet -r requirements.txt pyinstaller
.venv\Scripts\python tools_make_icon.py build\kulo.ico
.venv\Scripts\pyinstaller --noconfirm --clean --windowed --name Kulo `
  --icon build\kulo.ico `
  --add-data "kulo\icon.svg;kulo" `
  --paths ..\dahon --hidden-import dahon --collect-submodules dahon `
  --collect-all pypdfium2_raw --collect-all pypdfium2 --collect-all pikepdf --collect-all uharfbuzz `
  --collect-all pyhanko --collect-all pyhanko_certvalidator `
  --exclude-module pymupdf --exclude-module onnxruntime --exclude-module numpy `
  --exclude-module pymupdf4llm --exclude-module tkinter `
  --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineWidgets --exclude-module PySide6.QtWebEngineQuick --exclude-module PySide6.QtWebChannel --exclude-module PySide6.QtWebSockets --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick --exclude-module PySide6.QtQuick3D --exclude-module PySide6.QtQuickWidgets --exclude-module PySide6.Qt3DCore --exclude-module PySide6.Qt3DRender --exclude-module PySide6.Qt3DInput --exclude-module PySide6.Qt3DLogic --exclude-module PySide6.Qt3DAnimation --exclude-module PySide6.Qt3DExtras --exclude-module PySide6.QtMultimedia --exclude-module PySide6.QtMultimediaWidgets --exclude-module PySide6.QtCharts --exclude-module PySide6.QtDataVisualization --exclude-module PySide6.QtGraphs --exclude-module PySide6.QtPdf --exclude-module PySide6.QtPdfWidgets --exclude-module PySide6.QtBluetooth --exclude-module PySide6.QtNfc --exclude-module PySide6.QtPositioning --exclude-module PySide6.QtLocation --exclude-module PySide6.QtSensors --exclude-module PySide6.QtSerialPort --exclude-module PySide6.QtSql --exclude-module PySide6.QtTest --exclude-module PySide6.QtDesigner --exclude-module PySide6.QtHelp --exclude-module PySide6.QtOpenGL --exclude-module PySide6.QtOpenGLWidgets --exclude-module PySide6.QtRemoteObjects --exclude-module PySide6.QtScxml --exclude-module PySide6.QtSpatialAudio --exclude-module PySide6.QtTextToSpeech --exclude-module PySide6.QtNetworkAuth --exclude-module PySide6.QtHttpServer --exclude-module PySide6.QtUiTools --exclude-module PySide6.QtXml --exclude-module PySide6.QtConcurrent --exclude-module PySide6.QtStateMachine --exclude-module PySide6.QtSvgWidgets `
  kulo_launcher.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
# Drop parts Kulo never uses (Qt's software OpenGL)
$int = "dist\Kulo\_internal"
Remove-Item -Recurse -Force "$int\PySide6\opengl32sw.dll" -ErrorAction SilentlyContinue
Write-Host "`nBuilt: $PSScriptRoot\dist\Kulo\Kulo.exe"
