#!/usr/bin/env sh
# Isip: your learning hub. Opens in the browser; Ctrl+C stops it.
# Extra arguments go to isip, e.g.  ./isip.sh log statistics 40 "chapter 3"
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/isip" && exec "$ROOT/.venv/bin/python" -m isip "$@"
