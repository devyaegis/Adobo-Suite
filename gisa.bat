@echo off
rem Gisa: turns PDFs into AI reading notes (local AI via Ollama)
"%~dp0.venv\Scripts\python.exe" "%~dp0gisa\research_note.py" %*
