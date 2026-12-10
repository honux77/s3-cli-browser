#!/usr/bin/env bash
# 파이썬 패키지 빌드: dist/ 에 wheel + sdist (버전·태그는 건드리지 않음)
#   scripts/build-package.sh
# 릴리스(버전 올림 + 커밋 + 태그)는 scripts/release.py 를 사용
set -euo pipefail
source "$(dirname "$0")/_venv.sh" dev

echo "==> tests"
"$PY" -m pytest -q
echo "==> build"
rm -rf dist
"$PY" -m build
"$PY" -m twine check --strict dist/*
echo "==> done"
ls -1 dist/
