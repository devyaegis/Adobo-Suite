#!/usr/bin/env bash
# Adds Sarsa to your Linux app menu (KDE, GNOME, …) for the current user.
#   ./install-desktop.sh              add "Sarsa" to the app menu
#   ./install-desktop.sh --autostart  also start Sarsa's server when you log in (it opens no window by itself)
#   ./install-desktop.sh --remove     take both away again
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
APPS="$HOME/.local/share/applications"
DESKTOP="$APPS/sarsa.desktop"
AUTO="$HOME/.config/autostart/sarsa-server.desktop"
ICON="$HOME/.local/share/icons/hicolor/scalable/apps/sarsa.svg"

if [[ "${1:-}" == "--remove" ]]; then
  rm -f "$DESKTOP" "$AUTO" "$ICON"
  update-desktop-database "$APPS" 2>/dev/null || true
  echo "Sarsa removed from the app menu."
  exit 0
fi

# the suite's launcher (../sarsa.sh) when Sarsa lives inside Adobo, else Sarsa's own run.sh
RUN="$HERE/run.sh"
[[ -x "$HERE/../sarsa.sh" && -d "$HERE/../kulo" ]] && RUN="$(cd "$HERE/.." && pwd)/sarsa.sh"

mkdir -p "$APPS" "$(dirname "$ICON")"
cat > "$ICON" <<'SVG'
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><rect width="16" height="16" rx="4" fill="#8e93e3"/><rect x="3" y="3" width="4.5" height="4.5" rx="1.2" fill="#fff" opacity=".55"/><rect x="8.5" y="3" width="4.5" height="4.5" rx="1.2" fill="#fff" opacity=".8"/><rect x="3" y="8.5" width="4.5" height="4.5" rx="1.2" fill="#fff" opacity=".8"/><rect x="8.5" y="8.5" width="4.5" height="4.5" rx="1.2" fill="#fff"/></svg>
SVG
cat > "$DESKTOP" <<DESK
[Desktop Entry]
Type=Application
Name=Sarsa
GenericName=Learning hub
Comment=Your skills, curriculum and contribution chart (opens in the browser)
Exec=$RUN
Icon=sarsa
Terminal=false
Categories=Education;Office;
DESK
update-desktop-database "$APPS" 2>/dev/null || true
echo "Sarsa is in your app menu (it runs $RUN)."

if [[ "${1:-}" == "--autostart" ]]; then
  mkdir -p "$(dirname "$AUTO")"
  cat > "$AUTO" <<DESK
[Desktop Entry]
Type=Application
Name=Sarsa server
Exec=env SARSA_NO_BROWSER=1 $RUN
Icon=sarsa
Terminal=false
X-GNOME-Autostart-enabled=true
DESK
  echo "Sarsa's server will start when you log in; open http://127.0.0.1:5077 (or the menu entry) to use it."
fi
