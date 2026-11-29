#!/bin/bash
cd "$(dirname "$0")" || exit 1

if command -v python3 >/dev/null 2>&1; then
    PY=python3
elif command -v python >/dev/null 2>&1; then
    PY=python
else
    echo "[ERROR] Python 3.10+ not found. Install Python 3 and run: pip install -r requirements-gui.txt"
    read -r -p "Press Enter to close..."
    exit 1
fi

if [ -n "$1" ]; then
    "$PY" -m app.main --root "$1"
else
    "$PY" -m app.main
fi
