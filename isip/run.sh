#!/usr/bin/env sh
# Start Isip and open it in the browser (http://127.0.0.1:5077). Extra arguments go to isip, e.g. ./run.sh log rust 30
cd "$(dirname "$0")"
PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
exec "$PY" -m isip "$@"
