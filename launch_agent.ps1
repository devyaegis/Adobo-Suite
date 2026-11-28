# Parameters to capture which engine to launch
param (
    [string]$Mode = "menu"
)

Clear-Host
$WorkspacePath = "C:\Users\gabri\Desktop\llama_workspace"

# 1. Ensure Docker Desktop is active
if (!(Get-Process -Name "Docker Desktop" -ErrorAction SilentlyContinue)) {
    Write-Host "[!] Docker Desktop is closed. Initializing engine..." -ForegroundColor Yellow
    Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"
    Start-Sleep -Seconds 25
}

# 2. Sync to folder and ensure containers are running
cd $WorkspacePath
$null = docker compose up -d

# 3. Direct Route using the persistent memory terminal engine
switch ($Mode) {
    "coder" {
        $Host.UI.RawUI.WindowTitle = "AI Agent: Llama-Coder"
        docker compose exec -it workspace node chat_with_memory.js Llama-Coder
    }
    "writer" {
        $Host.UI.RawUI.WindowTitle = "AI Agent: Llama-Writer"
        docker compose exec -it workspace node chat_with_memory.js Llama-Writer
    }
    "organizer" {
        $Host.UI.RawUI.WindowTitle = "AI Agent: Llama-Organizer"
        docker compose exec -it workspace node chat_with_memory.js Llama-Organizer
    }
    "pdf2md" {
        $Host.UI.RawUI.WindowTitle = "Pipeline: PDF to Markdown"
        Write-Host "`nMake sure your PDF is copied inside your 'PDF' workspace folder first." -ForegroundColor Yellow
        $File = Read-Host "`nEnter the exact filename of the PDF (e.g., paper.pdf)"
        
        # Execute the advanced Python extraction inside the container
        docker compose exec -it workspace python3 convert_pdf_advanced.py "$File"
        Read-Host "`nPress Enter to exit pipeline"
    }
    "analyze" {
        $Host.UI.RawUI.WindowTitle = "Pipeline: Document Research Terminal"
        Write-Host "`nAvailable converted Markdown files:" -ForegroundColor Gray
        Get-ChildItem -Path .\2-research-writer\*.md | Select-Object Name
        
        $Choice = Read-Host "`nEnter name of the markdown file to load (include .md)"
        docker compose exec -it workspace node analyze_md.js "./2-research-writer/$Choice"
    }
    "note" {
        # Runs on the host (no container needed); uses Ollama on localhost:11434 (Docker or native).
        $Host.UI.RawUI.WindowTitle = "Pipeline: PDF to research note"
        $File = Read-Host "`nPDF file or folder of PDFs"
        python "$PSScriptRoot\research_note.py" $File.Trim('"')
        Read-Host "`nPress Enter to exit pipeline"
    }
    Default {
        Write-Host "No parameter specified. Exiting workspace." -ForegroundColor Red
        Start-Sleep -Seconds 2
    }
}