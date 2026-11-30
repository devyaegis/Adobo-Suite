#!/usr/bin/env sh
# Linux/macOS setup for Hain on its own: creates .venv and installs Hain and Dahon (the suite's PDF reader, ../dahon).
# The suite's installer (../install.sh) sets up every app at once; you don't need this one then.
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
if [ -f ../dahon/pyproject.toml ]; then .venv/bin/python -m pip install -e ../dahon
else echo "Dahon (../dahon) isn't next to Hain: reference PDFs won't show. Use the Adobo Suite's installer."; fi
.venv/bin/python -m pip install -r requirements.txt
echo "Done. Start with ./run.sh"
