#!/usr/bin/env bash
# AegisBrain 1-Line Bootstrap Installer (macOS / Linux / WSL)
# Works both via `curl -sSL https://raw.githubusercontent.com/PG300604/aegis-brain/main/install.sh | bash`
# and when executed directly from a local git clone.
set -euo pipefail

REPO_URL="https://github.com/PG300604/aegis-brain.git"
HOME_DIR="${HOME:-$(eval echo "~")}"
INSTALL_SRC="${HOME_DIR}/.aegis-brain/src"

echo "[AegisBrain] Bootstrapping installer..."

PYTHON_BIN=""
if command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN="python3"
elif command -v python >/dev/null 2>&1; then
  PYTHON_BIN="python"
else
  echo "[ERROR] Python 3.10+ is required. Please install Python 3.10+ and re-run."
  exit 1
fi

if ! command -v git >/dev/null 2>&1; then
  echo "[ERROR] Git is required. Please install git and re-run."
  exit 1
fi

LOCAL_ROOT=""
SCRIPT_PATH="${BASH_SOURCE[0]:-}"
if [ -n "$SCRIPT_PATH" ] && [ -f "$(cd "$(dirname "$SCRIPT_PATH")" && pwd)/package/install.py" ]; then
  LOCAL_ROOT="$(cd "$(dirname "$SCRIPT_PATH")" && pwd)"
elif [ -f "$(pwd)/package/install.py" ]; then
  LOCAL_ROOT="$(pwd)"
fi

if [ -z "$LOCAL_ROOT" ]; then
  mkdir -p "$(dirname "$INSTALL_SRC")"
  if [ -d "${INSTALL_SRC}/.git" ]; then
    echo "[AegisBrain] Updating existing source at ${INSTALL_SRC}..."
    git -C "$INSTALL_SRC" pull --ff-only origin main
  else
    echo "[AegisBrain] Cloning ${REPO_URL} -> ${INSTALL_SRC}..."
    rm -rf "$INSTALL_SRC"
    git clone --depth 1 "$REPO_URL" "$INSTALL_SRC"
  fi
  LOCAL_ROOT="$INSTALL_SRC"
fi

INSTALL_ARGS=()
for arg in "$@"; do
  case "$arg" in
    -y|--yes|-f|--force) INSTALL_ARGS+=("--yes") ;;
  esac
done
if [ ! -t 0 ] || [ -n "${CI:-}" ] || [ -n "${NONINTERACTIVE:-}" ]; then
  INSTALL_ARGS+=("--yes")
fi

"$PYTHON_BIN" "${LOCAL_ROOT}/package/install.py" "${INSTALL_ARGS[@]}"
PYTHONPATH="${LOCAL_ROOT}/package:${PYTHONPATH:-}" "$PYTHON_BIN" -m aegis.cli privacy clean >/dev/null 2>&1 || true
