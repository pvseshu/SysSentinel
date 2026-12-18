#!/bin/bash
# Starts SysSentinel from source on a Mac: bash run.sh
cd "$(dirname "$0")" || exit 1
if [ ! -x venv/bin/python ]; then
    for py in python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
        command -v "$py" >/dev/null && "$py" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null && break
        py=""
    done
    [ -n "$py" ] || { echo "Python 3.10 or newer is needed: https://www.python.org/downloads/"; exit 1; }
    "$py" -m venv venv && venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt || { rm -rf venv; exit 1; }
fi
exec venv/bin/python app.py
