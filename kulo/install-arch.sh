#!/usr/bin/env bash
# Install (or update / uninstall) Kulo (formerly Pagbabasa, Adobo and Folio) on Arch, CachyOS, EndeavourOS, Manjaro… for the
# current user. An older Adobo or Folio install is replaced (settings in ~/.config/Folio are kept and used).
#   ./install-arch.sh              install or update
#   ./install-arch.sh --default    install and make Kulo the default PDF app
#   ./install-arch.sh --uninstall  remove Kulo (your PDFs and settings are left alone)
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/.local/share/kulo"
BIN="$HOME/.local/bin/kulo"
DESKTOP="$HOME/.local/share/applications/kulo.desktop"
ICON="$HOME/.local/share/icons/hicolor/scalable/apps/kulo.svg"
# the app used to be called Pagbabasa, before that Adobo, and before that Folio
OLD=()
for n in pagbabasa adobo folio; do
  OLD+=("$HOME/.local/share/$n" "$HOME/.local/bin/$n" "$HOME/.local/share/applications/$n.desktop"
        "$HOME/.local/share/icons/hicolor/scalable/apps/$n.svg")
done

if [[ "${1:-}" == "--uninstall" ]]; then
  rm -rf "$APP" "$BIN" "$DESKTOP" "$ICON"
  update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
  echo "Kulo removed. Settings are in ~/.config/Folio if you want to delete them too."
  exit 0
fi

echo "==> Installing dependencies (needs sudo)"
sudo pacman -S --needed --noconfirm python pyside6 python-pikepdf python-pillow fontconfig desktop-file-utils

was_default=""
if [[ "$(xdg-mime query default application/pdf 2>/dev/null || true)" =~ ^(pagbabasa|adobo|folio)\.desktop$ ]]; then
  was_default=1
fi
for f in "${OLD[@]}"; do
  if [[ -e "$f" ]]; then
    echo "==> Removing the old Pagbabasa / Adobo / Folio install (now Kulo)"
    rm -rf "${OLD[@]}"
    break
  fi
done

echo "==> Copying Kulo to $APP"
mkdir -p "$APP" "$(dirname "$BIN")" "$(dirname "$DESKTOP")" "$(dirname "$ICON")"
rm -rf "$APP/kulo" "$APP/folio"
cp -r "$SRC/kulo" "$APP/"
# Dahon, the suite's PDF engine (next to Kulo in the Adobo Suite), and PDFium for it
if [[ -d "$SRC/../dahon/src/dahon" ]]; then rm -rf "$APP/dahon"; cp -r "$SRC/../dahon/src/dahon" "$APP/"; else
  echo "Dahon (../dahon) isn't next to Kulo: use the Adobo Suite's folder"; exit 1; fi
python -m venv --system-site-packages "$APP/.venv"
"$APP/.venv/bin/python" -m pip install --quiet --upgrade "pypdfium2>=4.30" "uharfbuzz>=0.39" "pyhanko>=0.25"
find "$APP" -name "__pycache__" -type d -prune -exec rm -rf {} +
cp "$SRC/kulo/icon.svg" "$ICON"

cat > "$BIN" <<LAUNCH
#!/usr/bin/env bash
PYTHONPATH="$APP\${PYTHONPATH:+:\$PYTHONPATH}" exec "$APP/.venv/bin/python" -m kulo "\$@"
LAUNCH
chmod +x "$BIN"

cat > "$DESKTOP" <<DESK
[Desktop Entry]
Type=Application
Name=Kulo
GenericName=PDF Reader & Editor
Comment=Read, annotate, edit, sign and organize PDFs
Exec=$BIN %F
Icon=kulo
Terminal=false
Categories=Office;Viewer;Graphics;
MimeType=application/pdf;application/vnd.comicbook+zip;image/png;image/jpeg;image/tiff;image/bmp;image/gif;image/webp;
StartupWMClass=kulo
DESK

update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" 2>/dev/null || true

if [[ "${1:-}" == "--default" || -n "$was_default" ]]; then
  xdg-mime default kulo.desktop application/pdf
  echo "==> Kulo is now the default PDF app"
fi

echo
echo "Kulo installed. Open it from the app menu, or run:  kulo file.pdf"
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) echo "Note: ~/.local/bin is not on your PATH. Add this to ~/.zshrc:  export PATH=\"\$HOME/.local/bin:\$PATH\"" ;;
esac
