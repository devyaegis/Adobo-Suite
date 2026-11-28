#!/usr/bin/env sh
# Adobo Write: research word processor
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/adobo-write" && exec "$ROOT/.venv/bin/python" -m verity "$@"
