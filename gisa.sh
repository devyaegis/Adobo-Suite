#!/usr/bin/env sh
# Gisa: turns PDFs into AI reading notes (local AI via Ollama)
ROOT="$(cd "$(dirname "$0")" && pwd)"
exec "$ROOT/.venv/bin/python" "$ROOT/gisa/research_note.py" "$@"
