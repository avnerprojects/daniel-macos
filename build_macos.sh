#!/usr/bin/env bash
# Builds dist/Daniel.app: XDC1 with clang, then Daniel with PyInstaller.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "This script is for macOS only."
  exit 1
fi

if ! xcode-select -p >/dev/null 2>&1; then
  echo "The Xcode command line tools are required. Install them with: xcode-select --install"
  exit 1
fi

VENV_DIR="$ROOT_DIR/.venv-macos-build"
PYTHON_BIN="$VENV_DIR/bin/python"

# Apple's own Python ships Tk 8.5, which is too old, and Homebrew's has no Tk unless python-tk is installed.
has_tk() {
  "$1" -c 'import sys, tkinter; sys.exit(not (sys.version_info >= (3, 10) and tkinter.TkVersion >= 8.6))' >/dev/null 2>&1
}

if ! has_tk "$PYTHON_BIN"; then
  rm -rf "$VENV_DIR"
  BASE_PYTHON=""
  for candidate in "${DANIEL_PYTHON:-}" python3 python3.14 python3.13 python3.12; do
    if [[ -n "$candidate" ]] && has_tk "$candidate"; then
      BASE_PYTHON="$candidate"
      break
    fi
  done
  if [[ -n "$BASE_PYTHON" ]]; then
    "$BASE_PYTHON" -m venv "$VENV_DIR"
  else
    # fetch a self-contained Python with Tk into this folder; nothing is installed system-wide.
    echo "No Python with Tk 8.6+ found, downloading one into .macos-python"
    python3 -m venv .macos-python/uv
    .macos-python/uv/bin/python -m pip install --quiet uv
    UV_PYTHON_INSTALL_DIR="$ROOT_DIR/.macos-python" \
      .macos-python/uv/bin/uv venv --quiet --seed --managed-python --python 3.13 "$VENV_DIR"
  fi
fi

"$PYTHON_BIN" -m pip install --quiet --disable-pip-version-check pyinstaller numpy pillow websocket-client

clang++ -O2 -std=c++17 -o src/xdc1 xdc1/xdc1.cpp

"$PYTHON_BIN" -m PyInstaller \
  --noconfirm \
  --clean \
  --windowed \
  --name Daniel \
  --icon src/icon.ico \
  --osx-bundle-identifier io.github.avnerprojects.daniel-macos \
  --hidden-import websocket \
  --add-binary "src/xdc1:." \
  --add-data "src/icon.ico:." \
  src/daniel.py

echo "Build complete: dist/Daniel.app"
