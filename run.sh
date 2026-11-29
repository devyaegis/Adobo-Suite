#!/usr/bin/env sh
# Run Pagbabasa (formerly Adobo / Folio) from source (Linux / macOS). Creates the venv on first run.
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt
fi
exec .venv/bin/python -m pagbabasa "$@"
