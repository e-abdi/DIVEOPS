#!/usr/bin/env bash
# Launch Glider Console. Safe to run from anywhere (e.g. a desktop launcher).
set -euo pipefail
cd "$(dirname "$0")"
if [ -x ".venv/bin/python3" ]; then
    exec .venv/bin/python3 -m glider_console.main "$@"
else
    exec python3 -m glider_console.main "$@"
fi
