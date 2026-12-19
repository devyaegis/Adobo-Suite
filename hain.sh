#!/usr/bin/env sh
# Hain: research word processor
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/hain" && exec "$ROOT/.venv/bin/python" -m hain "$@"
