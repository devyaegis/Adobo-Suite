#!/usr/bin/env sh
# Pagbabasa: PDF reader and editor
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/pagbabasa" && exec "$ROOT/.venv/bin/python" -m pagbabasa "$@"
