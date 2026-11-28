#!/usr/bin/env sh
# Adobo Learn: sets up Adobo, Adobo Write and Gisa in one virtual environment (.venv).
set -e
cd "$(dirname "$0")"
git submodule sync
git submodule update --init --recursive
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install --upgrade pip
# Adobo's package used to be called "folio"; drop the old install so the new path is used
.venv/bin/pip uninstall -y folio adobo >/dev/null 2>&1 || true
.venv/bin/pip install -e ./adobo
grep -Ev '^[[:space:]]*(adobo|folio)' adobo-write/requirements.txt > .venv/write-reqs.txt
.venv/bin/pip install -r .venv/write-reqs.txt
.venv/bin/python sync_sourcenote.py || true
echo "Done. Start with ./write.sh (Adobo Write), ./adobo.sh (Adobo) or ./gisa.sh (Gisa). For AI features: install Ollama, then 'ollama pull llama3.2'."
