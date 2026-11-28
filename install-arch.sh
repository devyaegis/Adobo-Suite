#!/usr/bin/env bash
# Install (or update / uninstall) Adobo (formerly Folio) on Arch, CachyOS, EndeavourOS, Manjaro… for the
# current user. An older Folio install is replaced (settings in ~/.config/Folio are kept and used).
#   ./install-arch.sh              install or update
#   ./install-arch.sh --default    install and make Adobo the default PDF app
#   ./install-arch.sh --uninstall  remove Adobo (your PDFs and settings are left alone)
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/.local/share/adobo"
BIN="$HOME/.local/bin/adobo"
DESKTOP="$HOME/.local/share/applications/adobo.desktop"
ICON="$HOME/.local/share/icons/hicolor/scalable/apps/adobo.svg"
# the app used to be called Folio
OLD=("$HOME/.local/share/folio" "$HOME/.local/bin/folio" "$HOME/.local/share/applications/folio.desktop"
     "$HOME/.local/share/icons/hicolor/scalable/apps/folio.svg")

if [[ "${1:-}" == "--uninstall" ]]; then
  rm -rf "$APP" "$BIN" "$DESKTOP" "$ICON"
  update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
  echo "Adobo removed. Settings are in ~/.config/Folio if you want to delete them too."
  exit 0
fi

echo "==> Installing dependencies (needs sudo)"
sudo pacman -S --needed --noconfirm python python-pymupdf pyside6 fontconfig desktop-file-utils

was_default=""
if [[ "$(xdg-mime query default application/pdf 2>/dev/null || true)" == "folio.desktop" ]]; then
  was_default=1
fi
if [[ -e "${OLD[0]}" || -e "${OLD[1]}" || -e "${OLD[2]}" ]]; then
  echo "==> Removing the old Folio install (now Adobo)"
  rm -rf "${OLD[@]}"
fi

echo "==> Copying Adobo to $APP"
mkdir -p "$APP" "$(dirname "$BIN")" "$(dirname "$DESKTOP")" "$(dirname "$ICON")"
rm -rf "$APP/folio"
cp -r "$SRC/folio" "$APP/"
find "$APP" -name "__pycache__" -type d -prune -exec rm -rf {} +
cp "$SRC/folio/icon.svg" "$ICON"

cat > "$BIN" <<LAUNCH
#!/usr/bin/env bash
PYTHONPATH="$APP\${PYTHONPATH:+:\$PYTHONPATH}" exec python -m folio "\$@"
LAUNCH
chmod +x "$BIN"

cat > "$DESKTOP" <<DESK
[Desktop Entry]
Type=Application
Name=Adobo
GenericName=PDF Reader & Editor
Comment=Read, annotate, edit, sign and organize PDFs
Exec=$BIN %F
Icon=adobo
Terminal=false
Categories=Office;Viewer;Graphics;
MimeType=application/pdf;application/oxps;application/vnd.ms-xpsdocument;application/epub+zip;image/png;image/jpeg;image/tiff;
StartupWMClass=adobo
DESK

update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" 2>/dev/null || true

if [[ "${1:-}" == "--default" || -n "$was_default" ]]; then
  xdg-mime default adobo.desktop application/pdf
  echo "==> Adobo is now the default PDF app"
fi

echo
echo "Adobo installed. Open it from the app menu, or run:  adobo file.pdf"
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) echo "Note: ~/.local/bin is not on your PATH. Add this to ~/.zshrc:  export PATH=\"\$HOME/.local/bin:\$PATH\"" ;;
esac
