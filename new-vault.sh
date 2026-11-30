#!/usr/bin/env sh
# Makes your own learning vault from Sahog and connects every Adobo Suite app to it.
#   ./new-vault.sh ~/Documents/my-learning
# Run ./install.sh first. Then open the new folder in Obsidian (Open folder as vault) and start Sarsa with its start.sh.
set -e
[ -n "$1" ] || { echo 'usage: ./new-vault.sh <new folder>, e.g. ./new-vault.sh ~/Documents/my-learning'; exit 2; }
SUITE="$(cd "$(dirname "$0")" && pwd)"
PY="$SUITE/.venv/bin/python"
[ -x "$PY" ] || { echo "Install the suite first: ./install.sh"; exit 1; }
if [ -d "$1" ] && [ -n "$(ls -A "$1")" ]; then
  echo "$1 already has files in it. Pick a new or empty folder."; exit 1
fi
mkdir -p "$1"
DEST="$(cd "$1" && pwd)"
cp -R "$SUITE/sahog/." "$DEST/"
mkdir -p "$DEST/.starter"
printf '%s\n' "$SUITE" > "$DEST/.starter/adobo-path"
chmod +x "$DEST/start.sh" "$DEST/setup.sh" 2>/dev/null || true
git -C "$DEST" init -q -b main
"$PY" "$DEST/.starter/connect.py" "$DEST" "$SUITE"
echo
echo "Your vault is ready: $DEST"
echo "  1. Obsidian: Open folder as vault, then pick it."
echo "  2. Start Sarsa: $DEST/start.sh"
echo "  3. Optional: make a private GitHub repo for it, then:  git -C \"$DEST\" remote add origin <its URL>"
echo "     Sarsa's Sync button then keeps it backed up and shared between your computers."
