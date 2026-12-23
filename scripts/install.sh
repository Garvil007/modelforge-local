#!/usr/bin/env bash
# Local install for macOS/Linux: Python venvs for packages/catalog, packages/db,
# apps/api and workers, plus npm install for apps/web. No AWS account, no Docker
# required. Safe to re-run.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

require_version() {
  local name="$1" have="$2" want_major="$3" want_minor="$4"
  local have_major have_minor
  have_major="$(echo "$have" | cut -d. -f1)"
  have_minor="$(echo "$have" | cut -d. -f2)"
  if [ "$have_major" -lt "$want_major" ] || { [ "$have_major" -eq "$want_major" ] && [ "$have_minor" -lt "$want_minor" ]; }; then
    echo "error: $name $have found, but >= ${want_major}.${want_minor} is required." >&2
    exit 1
  fi
}

if ! command -v python3 >/dev/null 2>&1; then
  echo "error: python3 not found on PATH. Install Python 3.11+ from https://python.org and retry." >&2
  exit 1
fi
PY_VERSION="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
require_version "Python" "$PY_VERSION" 3 11

if ! command -v node >/dev/null 2>&1; then
  echo "error: node not found on PATH. Install Node 20+ from https://nodejs.org and retry." >&2
  exit 1
fi
NODE_VERSION="$(node -v | sed 's/^v//' | cut -d. -f1)"
if [ "$NODE_VERSION" -lt 20 ]; then
  echo "error: Node $(node -v) found, but >= 20 is required." >&2
  exit 1
fi

venv_install() {
  local dir="$1"
  shift
  echo "==> $dir"
  python3 -m venv "$dir/.venv"
  "$dir/.venv/bin/pip" install --quiet --upgrade pip
  "$dir/.venv/bin/pip" install --quiet -e "$dir" "$@"
}

venv_install packages/catalog
venv_install packages/db
venv_install apps/api
venv_install workers

echo "==> apps/web (npm install)"
npm install --prefix apps/web

echo
echo "Install complete. Next steps:"
echo "  make agent    # start the local agent (default http://127.0.0.1:8420)"
echo "  make web      # start the frontend dev server (default http://localhost:5173)"
echo "See docs/LOCAL_SETUP.md for the pairing step and docs/TROUBLESHOOTING.md if"
echo "either command fails."
