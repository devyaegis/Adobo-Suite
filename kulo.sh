#!/usr/bin/env sh
# Kulo: PDF reader and editor
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/kulo" && exec "$ROOT/.venv/bin/python" -m kulo "$@"
