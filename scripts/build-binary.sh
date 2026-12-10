#!/usr/bin/env bash
# 실행파일 빌드 (현재 OS/CPU용)
#   scripts/build-binary.sh             폴더 형태 → dist-bin/hc/hc   (즉시 시작, 기본)
#   scripts/build-binary.sh --onefile   단일 파일 → dist-bin/hc      (복사는 쉽지만 시작이 ~2초 느림)
#   scripts/build-binary.sh --install   빌드 후 ~/.local/bin/hc 로 설치
set -euo pipefail
source "$(dirname "$0")/_venv.sh" dev,binary

install=0
onefile=0
args=()
for a in "$@"; do
  case "$a" in
    --install) install=1 ;;
    --onefile) onefile=1; args+=("$a") ;;
    *) args+=("$a") ;;
  esac
done

echo "==> tests"
"$PY" -m pytest -q
echo "==> pyinstaller"
"$PY" scripts/build_binary.py ${args[@]+"${args[@]}"}

if [ "$install" = 1 ]; then
  bin="$HOME/.local/bin"
  lib="$HOME/.local/lib/honux-commander"
  mkdir -p "$bin"
  rm -rf "$bin/hc" "$lib"
  if [ "$onefile" = 1 ]; then
    cp dist-bin/hc "$bin/hc"
  else
    mkdir -p "$(dirname "$lib")"
    cp -R dist-bin/hc "$lib"
    ln -s "$lib/hc" "$bin/hc"
  fi
  echo "==> installed $bin/hc ($("$bin/hc" --version))"
  case ":$PATH:" in *":$bin:"*) ;; *) echo "    (add $bin to PATH)";; esac
fi
