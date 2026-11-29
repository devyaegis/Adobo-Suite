#!/usr/bin/env sh
# Sulat: research word processor
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/sulat" && exec "$ROOT/.venv/bin/python" -m sulat "$@"
