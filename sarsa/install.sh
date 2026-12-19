#!/usr/bin/env sh
# Linux/macOS setup for Sarsa on its own: creates .venv here and installs Sarsa (Flask, Markdown).
#   ./install.sh               Sarsa only
#   ./install.sh --with-tools  Sarsa plus the other Adobo Suite apps next to it (../kulo, ../hain, ../gisa), so a
#                              skill's Workspace can open its files in them.
# The suite's own installer (../install.sh) sets up every app at once; you don't need this one then.
# Qt needs one system library for Kulo and Hain: libxcb-cursor0 (Debian/Ubuntu) or xcb-util-cursor (Arch/Fedora).
set -e
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
if [ "${1:-}" = "--with-tools" ]; then
  .venv/bin/pip uninstall -y pagbabasa folio adobo >/dev/null 2>&1 || true   # Kulo's old package names
  .venv/bin/pip install -e ../dahon -e ../kulo   # Dahon: the PDF engine Kulo, Hain and Gisa run on
  grep -Ev '^[[:space:]]*(kulo|pagbabasa|adobo|folio)' ../hain/requirements.txt > .venv/hain-reqs.txt
  .venv/bin/pip install -r .venv/hain-reqs.txt
  .venv/bin/pip install -r ../gisa/requirements.txt
  echo "Kulo, Hain and Gisa ready. For Gisa's AI: install Ollama (https://ollama.com), then: ollama pull llama3.2"
fi
echo "Done. Start with ./run.sh"
