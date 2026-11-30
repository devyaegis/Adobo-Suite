#!/usr/bin/env sh
# Adobo: sets up Sarsa, Kulo, Hain and Gisa in one virtual environment (.venv).
set -e
cd "$(dirname "$0")"
git submodule sync
git submodule update --init --recursive
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install --upgrade pip
# Kulo's package used to be called "adobo", and before that "folio"; drop the old install so the new path is used
.venv/bin/pip uninstall -y pagbabasa folio adobo >/dev/null 2>&1 || true
.venv/bin/pip install -e ./kulo
grep -Ev '^[[:space:]]*(kulo|pagbabasa|adobo|folio)' hain/requirements.txt > .venv/write-reqs.txt
.venv/bin/pip install -r .venv/write-reqs.txt
.venv/bin/pip install -r sarsa/requirements.txt
.venv/bin/python sync_sourcenote.py || true
echo "Done. Start with ./sarsa.sh (Sarsa, your learning hub), ./hain.sh (Hain), ./kulo.sh (Kulo) or ./gisa.sh (Gisa). For AI features: install Ollama, then 'ollama pull llama3.2'."
