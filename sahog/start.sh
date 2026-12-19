#!/usr/bin/env sh
# Opens Sarsa on this vault. Extra arguments go to Sarsa, e.g.  ./start.sh log adobo 30 "first session"
VAULT="$(cd "$(dirname "$0")" && pwd)"
ADOBO="$(cat "$VAULT/.starter/adobo-path" 2>/dev/null)"
[ -x "$ADOBO/.venv/bin/python" ] || { echo "Run ./setup.sh first."; exit 1; }
SARSA_HOME="$VAULT/Sarsa" exec sh "$ADOBO/sarsa.sh" "$@"
