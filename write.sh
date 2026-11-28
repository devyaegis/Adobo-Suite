#!/usr/bin/env sh
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/verity" && exec "$ROOT/.venv/bin/python" -m verity "$@"
