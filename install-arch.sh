#!/usr/bin/env bash
# Install (or update / uninstall) Folio on Arch, CachyOS, EndeavourOS, Manjaro… for the current user.
#   ./install-arch.sh              install or update
#   ./install-arch.sh --default    install and make Folio the default PDF app
#   ./install-arch.sh --uninstall  remove Folio (your PDFs and settings are left alone)
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/.local/share/folio"
BIN="$HOME/.local/bin/folio"
DESKTOP="$HOME/.local/share/applications/folio.desktop"
ICON="$HOME/.local/share/icons/hicolor/scalable/apps/folio.svg"

if [[ "${1:-}" == "--uninstall" ]]; then
  rm -rf "$APP" "$BIN" "$DESKTOP" "$ICON"
  update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
  echo "Folio removed. Settings are in ~/.config/Folio if you want to delete them too."
  exit 0
fi

echo "==> Installing dependencies (needs sudo)"
sudo pacman -S --needed --noconfirm python python-pymupdf pyside6 fontconfig desktop-file-utils

echo "==> Copying Folio to $APP"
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
Name=Folio
GenericName=PDF Reader & Editor
Comment=Read, annotate, edit, sign and organize PDFs
Exec=$BIN %F
Icon=folio
Terminal=false
Categories=Office;Viewer;Graphics;
MimeType=application/pdf;application/oxps;application/vnd.ms-xpsdocument;application/epub+zip;image/png;image/jpeg;image/tiff;
StartupWMClass=folio
DESK

update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" 2>/dev/null || true

if [[ "${1:-}" == "--default" ]]; then
  xdg-mime default folio.desktop application/pdf
  echo "==> Folio is now the default PDF app"
fi

echo
echo "Folio installed. Open it from the app menu, or run:  folio file.pdf"
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) echo "Note: ~/.local/bin is not on your PATH. Add this to ~/.zshrc:  export PATH=\"\$HOME/.local/bin:\$PATH\"" ;;
esac
