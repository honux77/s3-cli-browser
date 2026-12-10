# shellcheck shell=bash
# Shared helper: cd to repo root, make sure .venv exists with the given extras.
# usage: source scripts/_venv.sh dev,binary
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PY="$ROOT/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "==> creating .venv"
  python3 -m venv .venv
fi
echo "==> installing .[${1}]"
"$PY" -m pip install -q --disable-pip-version-check -e ".[${1}]"
