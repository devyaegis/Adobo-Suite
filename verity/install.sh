#!/usr/bin/env sh
# Linux/macOS setup: creates .venv and installs Verity + Folio (uses ../folio if present).
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
[ -f ../folio/pyproject.toml ] && .venv/bin/pip install -e ../folio
.venv/bin/pip install -r requirements.txt
echo "Done. Start with ./run.sh"
