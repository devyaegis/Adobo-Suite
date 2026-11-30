#!/usr/bin/env sh
# Start Sarsa and open it in the browser (http://127.0.0.1:5077). Extra arguments go to sarsa, e.g. ./run.sh log rust 30
cd "$(dirname "$0")"
PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
exec "$PY" -m sarsa "$@"
