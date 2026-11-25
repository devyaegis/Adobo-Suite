#!/usr/bin/env bash
# Install Folio on Arch / CachyOS for the current user, using the distro's PyMuPDF and PySide6.
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/.local/share/folio"

sudo pacman -S --needed --noconfirm python python-pymupdf pyside6

mkdir -p "$APP" "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/scalable/apps"
rm -rf "$APP/folio"
cp -r "$SRC/folio" "$APP/"
cp "$SRC/folio/icon.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/folio.svg"

cat > "$HOME/.local/bin/folio" <<LAUNCH
#!/usr/bin/env bash
cd "$APP" && exec python -m folio "\$@"
LAUNCH
chmod +x "$HOME/.local/bin/folio"

cat > "$HOME/.local/share/applications/folio.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Folio
GenericName=PDF Reader & Editor
Comment=Read, annotate, edit, sign and organize PDFs
Exec=$HOME/.local/bin/folio %F
Icon=folio
Terminal=false
Categories=Office;Viewer;Graphics;
MimeType=application/pdf;application/oxps;application/vnd.ms-xpsdocument;application/epub+zip;image/png;image/jpeg;image/tiff;
StartupWMClass=folio
DESK

update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
echo
echo "Installed. Run: folio   (or find Folio in the app menu)"
echo "Make it the default PDF app:  xdg-mime default folio.desktop application/pdf"
