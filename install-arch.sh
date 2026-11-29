#!/usr/bin/env bash
# Install (or update / uninstall) Pagbabasa (formerly Adobo, and before that Folio) on Arch, CachyOS, EndeavourOS, Manjaro… for the
# current user. An older Adobo or Folio install is replaced (settings in ~/.config/Folio are kept and used).
#   ./install-arch.sh              install or update
#   ./install-arch.sh --default    install and make Pagbabasa the default PDF app
#   ./install-arch.sh --uninstall  remove Pagbabasa (your PDFs and settings are left alone)
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/.local/share/pagbabasa"
BIN="$HOME/.local/bin/pagbabasa"
DESKTOP="$HOME/.local/share/applications/pagbabasa.desktop"
ICON="$HOME/.local/share/icons/hicolor/scalable/apps/pagbabasa.svg"
# the app used to be called Adobo, and before that Folio
OLD=()
for n in adobo folio; do
  OLD+=("$HOME/.local/share/$n" "$HOME/.local/bin/$n" "$HOME/.local/share/applications/$n.desktop"
        "$HOME/.local/share/icons/hicolor/scalable/apps/$n.svg")
done

if [[ "${1:-}" == "--uninstall" ]]; then
  rm -rf "$APP" "$BIN" "$DESKTOP" "$ICON"
  update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
  echo "Pagbabasa removed. Settings are in ~/.config/Folio if you want to delete them too."
  exit 0
fi

echo "==> Installing dependencies (needs sudo)"
sudo pacman -S --needed --noconfirm python python-pymupdf pyside6 fontconfig desktop-file-utils

was_default=""
if [[ "$(xdg-mime query default application/pdf 2>/dev/null || true)" =~ ^(adobo|folio)\.desktop$ ]]; then
  was_default=1
fi
for f in "${OLD[@]}"; do
  if [[ -e "$f" ]]; then
    echo "==> Removing the old Adobo / Folio install (now Pagbabasa)"
    rm -rf "${OLD[@]}"
    break
  fi
done

echo "==> Copying Pagbabasa to $APP"
mkdir -p "$APP" "$(dirname "$BIN")" "$(dirname "$DESKTOP")" "$(dirname "$ICON")"
rm -rf "$APP/pagbabasa" "$APP/folio"
cp -r "$SRC/pagbabasa" "$APP/"
find "$APP" -name "__pycache__" -type d -prune -exec rm -rf {} +
cp "$SRC/pagbabasa/icon.svg" "$ICON"

cat > "$BIN" <<LAUNCH
#!/usr/bin/env bash
PYTHONPATH="$APP\${PYTHONPATH:+:\$PYTHONPATH}" exec python -m pagbabasa "\$@"
LAUNCH
chmod +x "$BIN"

cat > "$DESKTOP" <<DESK
[Desktop Entry]
Type=Application
Name=Pagbabasa
GenericName=PDF Reader & Editor
Comment=Read, annotate, edit, sign and organize PDFs
Exec=$BIN %F
Icon=pagbabasa
Terminal=false
Categories=Office;Viewer;Graphics;
MimeType=application/pdf;application/oxps;application/vnd.ms-xpsdocument;application/epub+zip;image/png;image/jpeg;image/tiff;
StartupWMClass=pagbabasa
DESK

update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" 2>/dev/null || true

if [[ "${1:-}" == "--default" || -n "$was_default" ]]; then
  xdg-mime default pagbabasa.desktop application/pdf
  echo "==> Pagbabasa is now the default PDF app"
fi

echo
echo "Pagbabasa installed. Open it from the app menu, or run:  pagbabasa file.pdf"
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) echo "Note: ~/.local/bin is not on your PATH. Add this to ~/.zshrc:  export PATH=\"\$HOME/.local/bin:\$PATH\"" ;;
esac
