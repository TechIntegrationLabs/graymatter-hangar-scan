#!/usr/bin/env bash
# usage: ./scan.sh <object.stl> --out <dir> [--seed N] [--rovers R] [--crane C] [--no-eval]
cd "$(dirname "$0")" || exit 1
if [ -x .venv/Scripts/python.exe ]; then PY=.venv/Scripts/python.exe; elif [ -x .venv/bin/python ]; then PY=.venv/bin/python; else PY=python3; fi
exec "$PY" -m runner.scan "$@"
