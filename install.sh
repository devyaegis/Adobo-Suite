#!/usr/bin/env sh
# Sets up all three apps in one virtual environment (.venv).
set -e
cd "$(dirname "$0")"
git submodule update --init --recursive
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -e ./folio
grep -v '^[[:space:]]*folio' verity/requirements.txt > .venv/verity-reqs.txt
.venv/bin/pip install -r .venv/verity-reqs.txt
.venv/bin/python sync_sourcenote.py || true
echo "Done. Start with ./write.sh, ./folio.sh or ./note.sh. For AI features: install Ollama, then 'ollama pull llama3.2'."
