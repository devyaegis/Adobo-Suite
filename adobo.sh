#!/usr/bin/env sh
# Adobo: PDF reader and editor
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/adobo" && exec "$ROOT/.venv/bin/python" -m folio "$@"
