#!/usr/bin/env sh
# Linux/macOS setup: creates .venv and installs Sarsa (Flask, Markdown).
#   ./install.sh               Sarsa only
#   ./install.sh --with-tools  Sarsa plus the Adobo tools in tools/: Kulo (read), Hain (write), Gisa (AI notes),
#                              so a skill's Workspace can open its files in them. Run it again to update them.
# Qt needs one system library for Kulo and Hain: libxcb-cursor0 (Debian/Ubuntu) or xcb-util-cursor (Arch/Fedora).
set -e
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
if [ "${1:-}" = "--with-tools" ]; then
  mkdir -p tools
  for repo in Kulo Hain Gisa; do
    if [ -d "tools/$repo/.git" ]; then
      echo "==> Updating $repo"; git -C "tools/$repo" pull --ff-only
    else
      echo "==> Downloading $repo"; git clone "https://github.com/devyaegis/$repo.git" "tools/$repo"
    fi
  done
  .venv/bin/pip uninstall -y pagbabasa folio adobo >/dev/null 2>&1 || true   # Kulo's old package names
  .venv/bin/pip install -e tools/Kulo
  grep -Ev '^[[:space:]]*(kulo|pagbabasa|adobo|folio)' tools/Hain/requirements.txt > .venv/hain-reqs.txt
  .venv/bin/pip install -r .venv/hain-reqs.txt
  .venv/bin/pip install -r tools/Gisa/requirements.txt
  echo "Tools ready in tools/. For Gisa's AI: install Ollama (https://ollama.com), then: ollama pull llama3.2"
fi
echo "Done. Start with ./run.sh"
