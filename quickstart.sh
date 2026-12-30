#!/usr/bin/env bash
# AziQuant Pro V2 — 30-Second 1-Command Out-of-the-Box Launcher (macOS / Linux)
# Usage: ./quickstart.sh [--no-open] [--port 8765] [--data-dir PATH]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

if [ ! -x ".venv/bin/python" ]; then
  echo "[AziQuant] Initializing local Python virtual environment (.venv)..."
  if command -v uv >/dev/null 2>&1; then
    uv venv .venv --python ">=3.10"
    uv pip install --python .venv/bin/python -e .
  else
    PY_BIN="${PYTHON:-python3}"
    "$PY_BIN" -m venv .venv
    .venv/bin/python -m pip install --upgrade pip -q
    .venv/bin/python -m pip install -e . -q
  fi
elif ! .venv/bin/python -c "import zsbt, duckdb, pandas" >/dev/null 2>&1; then
  echo "[AziQuant] Installing local dependencies into .venv..."
  .venv/bin/python -m pip install -e . -q
fi

exec .venv/bin/python -m zsbt "$@"
