#!/usr/bin/env sh
# Adobo Starter (Linux/macOS): installs the Adobo apps and connects them to this vault.
#   ./setup.sh                        install into .adobo/ inside this vault (hidden from Obsidian, not synced)
#   ADOBO_DIR=~/Adobo ./setup.sh      use (or install) Adobo somewhere else
# Run it again any time to update the apps. Needs: git, Python 3.10+ (python3-venv on Debian/Ubuntu),
# and for the Qt apps libxcb-cursor0 (Debian/Ubuntu) or xcb-util-cursor (Arch/Fedora).
set -e
VAULT="$(cd "$(dirname "$0")" && pwd)"
ADOBO="${ADOBO_DIR:-$VAULT/.adobo}"
REPO="${ADOBO_REPO:-https://github.com/devyaegis/Adobo.git}"

for cmd in git python3; do
  command -v "$cmd" >/dev/null 2>&1 || { echo "Please install $cmd first."; exit 1; }
done

if [ -d "$ADOBO/.git" ]; then
  echo "==> Updating Adobo in $ADOBO"
  git -C "$ADOBO" pull --ff-only
else
  echo "==> Downloading Adobo into $ADOBO"
  git clone --recurse-submodules "$REPO" "$ADOBO"
fi
sh "$ADOBO/install.sh"

mkdir -p "$VAULT/.starter"
printf '%s\n' "$ADOBO" > "$VAULT/.starter/adobo-path"
"$ADOBO/.venv/bin/python" "$VAULT/.starter/connect.py" "$VAULT" "$ADOBO"
chmod +x "$VAULT/start.sh" 2>/dev/null || true
echo
echo "All set. Start Isip with ./start.sh and open this folder as a vault in Obsidian."
