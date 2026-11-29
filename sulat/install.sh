#!/usr/bin/env sh
# Linux/macOS setup: creates .venv and installs Sulat + Pagbabasa (uses ../pagbabasa if present).
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip uninstall -y adobo folio >/dev/null 2>&1 || true   # Pagbabasa's package used to be called adobo, and before that folio
if [ -f ../pagbabasa/pyproject.toml ]; then .venv/bin/pip install -e ../pagbabasa
elif [ -f ../folio/pyproject.toml ]; then .venv/bin/pip install -e ../folio; fi
.venv/bin/pip install -r requirements.txt
echo "Done. Start with ./run.sh"
