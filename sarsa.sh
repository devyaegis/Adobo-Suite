#!/usr/bin/env sh
# Sarsa: your learning hub. Opens in the browser; Ctrl+C stops it.
# Extra arguments go to sarsa, e.g.  ./sarsa.sh log statistics 40 "chapter 3"
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/sarsa" && exec "$ROOT/.venv/bin/python" -m sarsa "$@"
