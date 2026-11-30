#!/usr/bin/env sh
# Opens Isip on this vault. Extra arguments go to Isip, e.g.  ./start.sh log adobo 30 "first session"
VAULT="$(cd "$(dirname "$0")" && pwd)"
ADOBO="$(cat "$VAULT/.starter/adobo-path" 2>/dev/null)"
[ -x "$ADOBO/.venv/bin/python" ] || { echo "Run ./setup.sh first."; exit 1; }
ISIP_HOME="$VAULT/Isip" exec sh "$ADOBO/isip.sh" "$@"
