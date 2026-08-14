#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; cd "$ROOT"
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
if command -v npm >/dev/null 2>&1; then
  if ! command -v codex >/dev/null 2>&1; then npm install -g @openai/codex; fi
fi
echo "Setup complete. Run: codex login"
