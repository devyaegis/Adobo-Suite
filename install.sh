#!/usr/bin/env sh
# Linux/macOS setup: creates .venv and installs Adobo Write + Adobo (uses ../adobo if present).
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip uninstall -y folio >/dev/null 2>&1 || true   # Adobo's package used to be called folio
if [ -f ../adobo/pyproject.toml ]; then .venv/bin/pip install -e ../adobo
elif [ -f ../folio/pyproject.toml ]; then .venv/bin/pip install -e ../folio; fi
.venv/bin/pip install -r requirements.txt
echo "Done. Start with ./run.sh"
