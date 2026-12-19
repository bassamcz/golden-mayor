#!/usr/bin/env bash
# From clone to the page in your browser. Needs Python 3.11+ and nothing else.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ]; then
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "Golden Mayor needs Python 3.11 or newer, this is $(python3 -V 2>&1). Get it from python.org, then run ./start.sh again."; exit 1; }
  python3 -m venv .venv
fi
.venv/bin/pip install -q --disable-pip-version-check -r requirements.txt
[ -f my-data/config.yaml ] || [ -f data/thelook.duckdb ] || [ -f data/sample.duckdb ] || .venv/bin/python sample_data.py
exec .venv/bin/python app.py
