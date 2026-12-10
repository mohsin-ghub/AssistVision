#!/bin/sh
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv || python -m venv .venv
fi
.venv/bin/python -m pip install -r requirements-app.txt
if [ "${NO_FOOD_ID:-0}" != "1" ]; then
  if [ "$(uname -s)" = "Linux" ]; then
    .venv/bin/python -m pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements-food.txt
  else
    .venv/bin/python -m pip install -r requirements-food.txt
  fi
fi
if command -v xdg-open >/dev/null 2>&1; then
  xdg-open http://localhost:5000 >/dev/null 2>&1 &
elif command -v open >/dev/null 2>&1; then
  open http://localhost:5000 >/dev/null 2>&1 &
fi
exec .venv/bin/python app/app.py "$@"
