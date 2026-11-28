#!/usr/bin/env sh
ROOT="$(cd "$(dirname "$0")" && pwd)"
exec "$ROOT/.venv/bin/python" "$ROOT/research-bot/research_note.py" "$@"
