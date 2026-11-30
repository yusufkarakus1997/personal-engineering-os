#!/usr/bin/env bash
# Udemy Local Translator — doctor (bkz. tools/ops.py). Token değerini asla yazdırmaz.
set -euo pipefail
cd "$(dirname "$0")"
unset PYTHONPATH
PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
exec "$PY" tools/ops.py doctor "$@"
