#!/usr/bin/env sh
# Linux/macOS setup: creates .venv and installs Hain + Kulo (uses ../kulo if present).
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip uninstall -y pagbabasa adobo folio >/dev/null 2>&1 || true   # Kulo's package used to be called adobo, and before that folio
if [ -f ../kulo/pyproject.toml ]; then .venv/bin/pip install -e ../kulo
elif [ -f ../folio/pyproject.toml ]; then .venv/bin/pip install -e ../folio; fi
if [ -f ../dahon/pyproject.toml ]; then .venv/bin/python -m pip install -e ../dahon; fi
.venv/bin/pip install -r requirements.txt
echo "Done. Start with ./run.sh"
