#!/usr/bin/env sh
# Adobo Suite: sets up Sarsa, Kulo, Hain and Gisa in one virtual environment (.venv). Run it again to update.
set -e
cd "$(dirname "$0")"
HERE="$(pwd)"
# A .venv made in another folder (the suite was moved or renamed) has old paths baked in: start it fresh.
made_in="$(sed -n 's/^command = .*-m venv //p' .venv/pyvenv.cfg 2>/dev/null)"
if [ -n "$made_in" ] && [ "$made_in" != "$HERE/.venv" ]; then
  echo "==> The suite folder moved; rebuilding .venv"
  rm -rf .venv
fi
[ -x .venv/bin/python ] || python3 -m venv .venv
PY=.venv/bin/python
$PY -m pip install --upgrade pip
# Kulo's package used to be called "pagbabasa", "adobo" and "folio"; drop an old install so the new path is used
$PY -m pip uninstall -y pagbabasa folio adobo >/dev/null 2>&1 || true
$PY -m pip install -e ./dahon
$PY -m pip install -e ./kulo
grep -Ev '^[[:space:]]*(kulo|pagbabasa|adobo|folio)' hain/requirements.txt > .venv/write-reqs.txt
$PY -m pip install -r .venv/write-reqs.txt
$PY -m pip install -r sarsa/requirements.txt
$PY -m pip install -r gisa/requirements.txt
$PY sync_sourcenote.py
# Text recognition for scanned PDFs (Gisa, Kulo) uses the Tesseract program
if ! command -v tesseract >/dev/null 2>&1; then
  echo "Scanned PDFs (and captions shown in reels, for Sarsa) need Tesseract. Install it with:"
  echo "  Arch / CachyOS:  sudo pacman -S tesseract tesseract-data-eng"
  echo "  Ubuntu / Debian: sudo apt install tesseract-ocr tesseract-ocr-eng"
fi
# Sarsa, Kulo and Hain in the app menu; sarsa, kulo, hain and gisa in the terminal
bash ./make-shortcuts.sh
echo "Done. Open Sarsa, Kulo or Hain from your app menu (or type sarsa, kulo, hain, gisa in a terminal)."
echo "For AI features: install Ollama, then 'ollama pull llama3.2'."
