# Builds a standalone Pagbabasa.exe in dist\Pagbabasa\ (the target PC doesn't need Python).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv\Scripts\python.exe)) { py -3 -m venv .venv }
.venv\Scripts\python -m pip install --quiet --upgrade pip
.venv\Scripts\python -m pip install --quiet -r requirements.txt pyinstaller
.venv\Scripts\python tools_make_icon.py build\pagbabasa.ico
.venv\Scripts\pyinstaller --noconfirm --clean --windowed --name Pagbabasa `
  --icon build\pagbabasa.ico `
  --add-data "pagbabasa\icon.svg;pagbabasa" `
  --exclude-module pymupdf.layout --exclude-module onnxruntime --exclude-module numpy `
  --exclude-module pymupdf4llm --exclude-module PIL --exclude-module tkinter `
  --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineWidgets --exclude-module PySide6.QtWebEngineQuick --exclude-module PySide6.QtWebChannel --exclude-module PySide6.QtWebSockets --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick --exclude-module PySide6.QtQuick3D --exclude-module PySide6.QtQuickWidgets --exclude-module PySide6.Qt3DCore --exclude-module PySide6.Qt3DRender --exclude-module PySide6.Qt3DInput --exclude-module PySide6.Qt3DLogic --exclude-module PySide6.Qt3DAnimation --exclude-module PySide6.Qt3DExtras --exclude-module PySide6.QtMultimedia --exclude-module PySide6.QtMultimediaWidgets --exclude-module PySide6.QtCharts --exclude-module PySide6.QtDataVisualization --exclude-module PySide6.QtGraphs --exclude-module PySide6.QtPdf --exclude-module PySide6.QtPdfWidgets --exclude-module PySide6.QtBluetooth --exclude-module PySide6.QtNfc --exclude-module PySide6.QtPositioning --exclude-module PySide6.QtLocation --exclude-module PySide6.QtSensors --exclude-module PySide6.QtSerialPort --exclude-module PySide6.QtSql --exclude-module PySide6.QtTest --exclude-module PySide6.QtDesigner --exclude-module PySide6.QtHelp --exclude-module PySide6.QtOpenGL --exclude-module PySide6.QtOpenGLWidgets --exclude-module PySide6.QtRemoteObjects --exclude-module PySide6.QtScxml --exclude-module PySide6.QtSpatialAudio --exclude-module PySide6.QtTextToSpeech --exclude-module PySide6.QtNetworkAuth --exclude-module PySide6.QtHttpServer --exclude-module PySide6.QtUiTools --exclude-module PySide6.QtXml --exclude-module PySide6.QtConcurrent --exclude-module PySide6.QtStateMachine --exclude-module PySide6.QtSvgWidgets `
  pagbabasa_launcher.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
# Drop parts Pagbabasa never uses (PyMuPDF's AI layout models and C headers, Qt's software OpenGL)
$int = "dist\Pagbabasa\_internal"
Remove-Item -Recurse -Force "$int\pymupdf\layout", "$int\pymupdf\mupdf-devel", "$int\PySide6\opengl32sw.dll" -ErrorAction SilentlyContinue
Write-Host "`nBuilt: $PSScriptRoot\dist\Pagbabasa\Pagbabasa.exe"
