#!/usr/bin/env bash
# Launch Glider Console from the repo root.
set -euo pipefail
cd "$(dirname "$0")"
python3 -m glider_console.main "$@"
