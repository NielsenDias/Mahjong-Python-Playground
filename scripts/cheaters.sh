#!/usr/bin/env bash
# Cheating networks (design: docs/superpowers/specs/2026-12-23-cheating-networks-design.md):
# fabricate games of the cheating teacher, clone it into a network that sees hidden
# information, package it (plus the occasional-cheater mix seat) and place everything in
# Elo World. Resumable: every step skips once its output exists. ONLY_TRAIN=1 stops after
# training.
#
#   systemd-run --user --unit=mj-cheaters --collect scripts/cheaters.sh
set -u
cd "$(dirname "$0")/.."
. .venv/bin/activate
mkdir -p logs data/fab runs
exec >> logs/cheaters.log 2>&1
NETS=src/mahjong_playground/train/nets
BC=runs/bc1/best.pt
GAMES=${GAMES:-30000}
MIN_FREE_MB=${MIN_FREE_MB:-1500}

wait_for_memory() {
  while :; do
    avail=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
    [ "$avail" -ge "$MIN_FREE_MB" ] && return
    echo "   only ${avail} MB free; waiting $(date +%T)"
    sleep 60
  done
}
( while sleep 5; do
    avail=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
    if [ "$avail" -lt 800 ]; then
      echo "== WATCHDOG: only ${avail} MB free, stopping the current step $(date)"
      pkill -f "mahjong-bc" ; pkill -f "bin/mahjong-eloworld"
    fi
  done ) &
WATCH=$!
trap 'kill $WATCH 2>/dev/null' EXIT

echo "== cheaters start $(date)"

# 1. the teacher's games (only its seat is a training target; oracle planes on)
if [ ! -f data/fab/cheater.npz ]; then
  echo "== fabricate $GAMES games $(date)"
  wait_for_memory
  mahjong-bc fabricate cheater -o data/fab/cheater.tmp.npz --games "$GAMES" --workers 4 &&
    mv data/fab/cheater.tmp.npz data/fab/cheater.npz || exit 1
fi

# 2. the cheater network: the Houou network widened with the oracle planes
if [ ! -f runs/cheater/done ]; then
  echo "== train $(date)"
  rm -rf runs/cheater
  wait_for_memory
  mahjong-bc train data/fab/cheater.npz -o runs/cheater --resume "$BC" --oracle \
    --steps 20000 --lr 3e-4 --workers 2 --threads 4 --buffer 16384 --eval-every 1000 &&
    touch runs/cheater/done || exit 1
fi
[ "${ONLY_TRAIN:-0}" = 1 ] && { echo "== trained, stopping (ONLY_TRAIN) $(date)"; exit 0; }

# 3. package: the full cheater and the occasional-cheater mix seat
if [ ! -f "$NETS/cheater.npz" ]; then
  echo "== export $(date)"
  python -m mahjong_playground.train.export_npz runs/cheater/best.pt "$NETS/cheater.npz" \
    --label "Cheater: sees everything" \
    --desc "The Houou network taught to cheat: it sees every hand and the wall, never deals in when it can avoid it and picks the discards its real next draws favour." ||
    exit 1
fi
if [ ! -f "$NETS/cheater-sometimes.npz" ]; then
  python -m mahjong_playground.train.numpy_net mix "$NETS/cheater-sometimes.npz" cheater 0.25 \
    --label "Cheater: peeks sometimes" \
    --desc "Plays the honest Houou network, but on a quarter of its moves (chosen at random) plays the cheater network instead, which sees every hand and the wall." ||
    exit 1
fi

# 4. placement in Elo World (cached games are reused; only new pairings play)
echo "== placement $(date)"
wait_for_memory
YOU=""
[ -f runs/you/you.npz ] && YOU=",net:runs/you/you.npz"
mahjong-eloworld --bots "all,nets,ckpt:runs/bc1/best.pt,ckpt:runs/ppo_baseline/last.pt$YOU" \
  --seeds 20 --workers 4 -o eloworld/full
echo "== cheaters done $(date)"
