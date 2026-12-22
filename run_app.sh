#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -w "$SCRIPT_DIR" ]; then
  LOG_FILE="$SCRIPT_DIR/app_launch.log"
else
  mkdir -p "${HOME:-/tmp}/DataAnalystStudio"
  LOG_FILE="${HOME:-/tmp}/DataAnalystStudio/app_launch.log"
fi

if [ -x "$SCRIPT_DIR/.venv/bin/python" ]; then
  PY="$SCRIPT_DIR/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PY="$(command -v python3)"
else
  echo "Python 3 not found. Install Python 3.10+ first." >&2
  exit 1
fi

exec "$PY" "$SCRIPT_DIR/data_analyst_app.py" "$@" >>"$LOG_FILE" 2>&1
