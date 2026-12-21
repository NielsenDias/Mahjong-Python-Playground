#!/usr/bin/env bash
# Launch the GUI with every network we have locally as a seat:
#   Mortal weights in $MORTAL_WEIGHTS (default ~/Documents/git/ext/weights/*.pth), with
#   MORTAL_DIR pointing at Mortal's mortal/ directory, and runs/*/best.pt checkpoints.
# Extra arguments go to mahjong-gui (e.g. --no-browser, --port 9000).
set -euo pipefail
cd "$(dirname "$0")/.."
export MORTAL_DIR="${MORTAL_DIR:-$HOME/Documents/git/ext/Mortal/mortal}"
weights="${MORTAL_WEIGHTS:-$HOME/Documents/git/ext/weights}"
args=()
shopt -s nullglob
for w in "$weights"/*.pth; do args+=(--bot "mortal:$w"); done
for c in runs/*/best.pt; do args+=(--bot "ckpt:$c"); done
gui=mahjong-gui
[ -x .venv/bin/mahjong-gui ] && gui=.venv/bin/mahjong-gui
exec "$gui" "${args[@]}" "$@"
