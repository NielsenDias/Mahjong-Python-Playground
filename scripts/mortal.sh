#!/usr/bin/env bash
# Mortal in Elo World: places Mortal v4 and v3 against the whole field (cached games are
# reused, only new pairings play). Mortal takes ~400-550 MB per worker, so 2 workers and a
# memory watchdog. Resumable: re-running continues from the cache.
#
#   systemd-run --user --unit=mj-mortal --collect scripts/mortal.sh
set -u
cd "$(dirname "$0")/.."
. .venv/bin/activate
mkdir -p logs
exec >> logs/mortal.log 2>&1
EXT=${EXT:-$HOME/Documents/git/ext}
export MORTAL_DIR=${MORTAL_DIR:-$EXT/Mortal/mortal}
W=$EXT/weights
MIN_FREE_MB=${MIN_FREE_MB:-2000}

while systemctl --user is-active --quiet mj-cheaters; do sleep 60; done  # one job at a time
while :; do
  avail=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
  [ "$avail" -ge "$MIN_FREE_MB" ] && break
  echo "   only ${avail} MB free; waiting $(date +%T)"
  sleep 60
done
( while sleep 5; do
    avail=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
    if [ "$avail" -lt 800 ]; then
      echo "== WATCHDOG: only ${avail} MB free, stopping $(date)"
      pkill -f "bin/mahjong-eloworld"
    fi
  done ) &
WATCH=$!
trap 'kill $WATCH 2>/dev/null' EXIT

echo "== mortal placement $(date)"
YOU=""
[ -f runs/you/you.npz ] && YOU=",net:runs/you/you.npz"
mahjong-eloworld \
  --bots "all,nets,ckpt:runs/bc1/best.pt,ckpt:runs/ppo_baseline/last.pt$YOU,mortal:$W/mortal_582500.pth,mortal:$W/mortal3.pth" \
  --seeds 20 --workers 2 -o eloworld/full
echo "== mortal done $(date)"
