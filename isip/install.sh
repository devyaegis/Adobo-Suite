#!/usr/bin/env sh
# Linux/macOS setup: creates .venv and installs Isip's two dependencies (Flask, Markdown).
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
echo "Done. Start with ./run.sh"
