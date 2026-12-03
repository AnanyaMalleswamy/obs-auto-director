#!/usr/bin/env bash
# Run the silence logger with the example timeline.
#
# Usage:   scripts/run_check.sh runs/NAME.csv
# Setup:   export OBS_PASSWORD=yourpassword   (once, in ~/.zshrc / terminal)

set -euo pipefail

if [ $# -lt 1 ]; then
  echo "usage: $0 runs/NAME.csv" >&2
  exit 1
fi

: "${OBS_PASSWORD:?set OBS_PASSWORD first, e.g. export OBS_PASSWORD=yourpassword}"

cd "$(dirname "$0")/.."
python scripts/silence_log.py --password "$OBS_PASSWORD" --script examples/example_script.txt --out "$1"
