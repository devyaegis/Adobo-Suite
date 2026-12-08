#!/usr/bin/env bash
# Adds the Adobo Suite to Linux like any other app (KDE, GNOME, …), for the current user: Sarsa, Kulo and Hain in the
# app menu with their icons (search for them, pin them to the taskbar), and the commands sarsa, kulo, hain and gisa in
# the terminal. install.sh runs this for you. Run it again after moving the suite folder.
#   ./make-shortcuts.sh               add or update
#   ./make-shortcuts.sh --autostart   also start Sarsa's server in the background when you log in
#   ./make-shortcuts.sh --remove      take everything away again (your notes and settings stay)
set -euo pipefail
SUITE="$(cd "$(dirname "$0")" && pwd)"
APPS="$HOME/.local/share/applications"
ICONS="$HOME/.local/share/icons/hicolor/scalable/apps"
BIN="$HOME/.local/bin"
AUTO="$HOME/.config/autostart/sarsa-server.desktop"
NAMES=(sarsa kulo hain)

refresh() {
  update-desktop-database "$APPS" 2>/dev/null || true
  gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
  command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 --noincremental >/dev/null 2>&1 || true   # KDE's app menu
}

if [[ "${1:-}" == "--remove" ]]; then
  for n in "${NAMES[@]}"; do rm -f "$APPS/$n.desktop" "$ICONS/$n.svg"; done
  for n in "${NAMES[@]}" gisa; do
    grep -qs "Adobo Suite" "$BIN/$n" && rm -f "$BIN/$n"        # only the launchers made here
  done
  rm -f "$AUTO"
  refresh
  echo "Removed the Adobo Suite from the app menu and the terminal."
  exit 0
fi

if [[ ! -x "$SUITE/.venv/bin/python" ]]; then
  echo "Run ./install.sh first (it sets up the suite, then runs this)."
  exit 1
fi

mkdir -p "$APPS" "$ICONS" "$BIN"
cp "$SUITE/sarsa/sarsa/static/sarsa.svg" "$ICONS/sarsa.svg"
cp "$SUITE/kulo/kulo/icon.svg" "$ICONS/kulo.svg"
cp "$SUITE/hain/hain/icon.svg" "$ICONS/hain.svg"

# name | menu label | comment | launcher and its arguments | categories | file types it opens
entry() {
  local file="$APPS/$1.desktop"
  {
    echo "[Desktop Entry]"
    echo "Type=Application"
    echo "Name=$2"
    echo "GenericName=$3"
    echo "Comment=$3 (Adobo Suite)"
    echo "Exec=\"$SUITE/$1.sh\" $4"
    echo "Icon=$1"
    echo "Terminal=false"
    echo "Categories=$5"
    echo "StartupWMClass=$1"
    echo "StartupNotify=true"
    [[ -n "${6:-}" ]] && echo "MimeType=$6"
    echo "Keywords=Adobo;research;$2;"
  } > "$file"
  chmod +x "$file"
}
entry sarsa "Sarsa" "Learning hub: skills, curricula and goals" "--app" "Education;Office;"
entry kulo "Kulo" "Read, highlight and annotate PDFs" "%F" "Office;Viewer;Graphics;" "application/pdf;"
entry hain "Hain" "Write papers; cite and check your sources" "%F" "Office;WordProcessor;"

# terminal commands: sarsa, kulo, hain, gisa (from anywhere)
for n in "${NAMES[@]}" gisa; do
  if [[ -e "$BIN/$n" ]] && ! grep -qs "Adobo Suite" "$BIN/$n"; then
    mv "$BIN/$n" "$BIN/$n.old"                 # an older separate install (e.g. Kulo's install-arch.sh)
    echo "Kept the old $BIN/$n as $n.old"
  fi
  printf '#!/usr/bin/env sh\n# Adobo Suite launcher (made by make-shortcuts.sh)\nexec "%s/%s.sh" "$@"\n' "$SUITE" "$n" > "$BIN/$n"
  chmod +x "$BIN/$n"
done

if [[ "${1:-}" == "--autostart" ]]; then
  mkdir -p "$(dirname "$AUTO")"
  cat > "$AUTO" <<DESK
[Desktop Entry]
Type=Application
Name=Sarsa server
Exec=env SARSA_NO_BROWSER=1 "$SUITE/sarsa.sh"
Icon=sarsa
Terminal=false
X-GNOME-Autostart-enabled=true
DESK
fi

refresh
echo "Ready: Sarsa, Kulo and Hain are in your app menu; sarsa, kulo, hain and gisa work in the terminal."
[[ -f "$AUTO" ]] && echo "Sarsa's server starts when you log in."
case ":$PATH:" in *":$BIN:"*) ;; *) echo "Add $BIN to your PATH for the terminal commands (open a new terminal after)." ;; esac
if ! command -v chromium >/dev/null && ! command -v google-chrome-stable >/dev/null && ! command -v brave >/dev/null \
   && ! command -v microsoft-edge-stable >/dev/null; then
  echo "Sarsa opens in its own window with a Chromium-based browser (sudo pacman -S chromium); without one it opens a browser tab."
fi
