#!/usr/bin/env bash
# Starts the local ModelForge agent (uvicorn) with a configurable port and storage
# directory. Run scripts/install.sh first.
#
# Usage:
#   scripts/start-agent.sh                       # defaults: port 8420, ~/.modelforge
#   MF_AGENT_PORT=9000 scripts/start-agent.sh     # custom port
#   MF_STORAGE_ROOT=/path/to/dir scripts/start-agent.sh   # custom storage directory
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../apps/api"

if [ ! -x ".venv/bin/python" ]; then
  echo "error: apps/api/.venv not found. Run scripts/install.sh first." >&2
  exit 1
fi

export MF_AGENT_PORT="${MF_AGENT_PORT:-8420}"
export MF_AGENT_HOST="${MF_AGENT_HOST:-127.0.0.1}"
export MF_STORAGE_ROOT="${MF_STORAGE_ROOT:-$HOME/.modelforge}"

exec .venv/bin/python -u run_agent.py
