# Gisa launcher for Windows. Runs on the host; uses Ollama on localhost:11434 (or $env:OLLAMA_HOST).
#   launch_agent.ps1 -Mode note | find | ask | pdf2md
param (
    [string]$Mode = "note"
)

$Python = if (Test-Path "$PSScriptRoot\..\.venv\Scripts\python.exe") { "$PSScriptRoot\..\.venv\Scripts\python.exe" }
          elseif (Test-Path "$PSScriptRoot\.venv\Scripts\python.exe") { "$PSScriptRoot\.venv\Scripts\python.exe" }
          else { "python" }
$Gisa = "$PSScriptRoot\gisa.py"

switch ($Mode) {
    "note" {
        $Host.UI.RawUI.WindowTitle = "Gisa: PDF to research note"
        $File = Read-Host "`nPDF file or folder of PDFs"
        & $Python $Gisa note $File.Trim('"')
    }
    "find" {
        $Host.UI.RawUI.WindowTitle = "Gisa: search source notes"
        $Query = Read-Host "`nSearch for"
        & $Python $Gisa find $Query
    }
    "ask" {
        $Host.UI.RawUI.WindowTitle = "Gisa: ask a source"
        $Key = Read-Host "`nSource (citekey from find, or a note's .md path)"
        $Question = Read-Host "Question"
        & $Python $Gisa ask $Key.Trim('"') $Question
    }
    "pdf2md" {
        $Host.UI.RawUI.WindowTitle = "Gisa: PDF to Markdown"
        $File = Read-Host "`nPDF file"
        & $Python "$PSScriptRoot\convert_pdf_advanced.py" $File.Trim('"')
    }
    Default {
        Write-Host "Modes: note, find, ask, pdf2md" -ForegroundColor Red
        exit 1
    }
}
Read-Host "`nPress Enter to close"
