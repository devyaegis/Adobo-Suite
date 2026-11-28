#!/usr/bin/env sh
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/folio" && exec "$ROOT/.venv/bin/python" -m folio "$@"
