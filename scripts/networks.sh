#!/usr/bin/env bash
# Network ladder pipeline (design: docs/superpowers/specs/2026-12-22-network-ladder-design.md).
#
# Fabricates teacher games, trains one small network per teacher profile, packages it as
# a numpy seat (src/mahjong_playground/train/nets/NAME.npz) and places the networks in
# Elo World. Every step skips work whose output exists, so rerunning resumes.
#
# Detached from the terminal / Se-Guru (survives closing them; not a logout or reboot):
#   systemd-run --user --unit=mj-networks --collect scripts/networks.sh
#   journalctl --user -u mj-networks -f        # or: tail -f logs/networks.log
#   systemctl --user stop mj-networks          # stop (rerun later to resume)
set -u
cd "$(dirname "$0")/.."
. .venv/bin/activate
mkdir -p logs data/fab runs/ladder src/mahjong_playground/train/nets
exec >> logs/networks.log 2>&1
NETS=src/mahjong_playground/train/nets
MIN_FREE_MB=${MIN_FREE_MB:-1500}

wait_for_memory() {
  while :; do
    avail=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
    [ "$avail" -ge "$MIN_FREE_MB" ] && return
    echo "   only ${avail} MB free; waiting $(date +%T)"
    sleep 60
  done
}

# watchdog: a step that pushes free memory under 800 MB is stopped (and retried on rerun)
( while sleep 5; do
    avail=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
    if [ "$avail" -lt 800 ]; then
      echo "== WATCHDOG: only ${avail} MB free, stopping the current step $(date)"
      pkill -f "mahjong-bc train" ; pkill -f "bin/mahjong-eloworld"
    fi
  done ) &
WATCH=$!
trap 'kill $WATCH 2>/dev/null' EXIT

# profile channels blocks hidden steps temperature
ladder() {
  local p=$1 out=runs/ladder/$1
  if [ -f "$NETS/$p.npz" ]; then echo "== $p: packaged already"; return 0; fi
  echo "== $p $(date)"
  wait_for_memory
  if [ ! -f "data/fab/$p.npz" ]; then
    mahjong-bc fabricate "$p" -o "data/fab/$p.tmp.npz" --games 20000 --workers 4 &&
      mv "data/fab/$p.tmp.npz" "data/fab/$p.npz" || return 1
  fi
  if [ ! -f "$out/done" ]; then
    rm -rf "$out"
    wait_for_memory
    mahjong-bc train "data/fab/$p.npz" -o "$out" --steps "$5" --channels "$2" --blocks "$3" \
      --hidden "$4" --workers 2 --threads 4 --buffer 16384 --eval-every 1000 &&
      touch "$out/done" || return 1
  fi
  python -m mahjong_playground.train.teacher export "$p" "$out/best.pt" "$NETS/$p.tmp.npz" &&
    python -c "from mahjong_playground.train.numpy_net import set_temperature as s; s('$NETS/$p.tmp.npz', $6)" &&
    mv "$NETS/$p.tmp.npz" "$NETS/$p.npz"
}

echo "== network ladder start $(date)"
# Temperatures spread the ladder (average place against three heuristic bots, 240 games,
# 2026-12-22; 2.5 = the heuristic's level): top move always (0) to sampled (1).
ladder steady      24 2 96  10000 0     # 2.51
ladder pusher      24 2 96  10000 0     # 2.55
ladder dama-lover  24 2 96  10000 0     # 2.64
ladder shape-light 32 2 128 12000 0.5   # 2.68
ladder chicken     24 2 96  10000 0.5   # 2.78
ladder rookie      16 1 64  8000  0     # 2.89
ladder shape-mid   24 2 96  10000 0.75  # 2.85
ladder call-happy  16 1 64  8000  0.5   # 3.11
ladder shape-heavy 16 1 64  8000  1     # 3.30
ladder beginner    16 1 64  6000  1     # 3.51

if [ "${SKIP_PLACEMENT:-0}" != 1 ]; then
  echo "== placement in Elo World $(date)"
  wait_for_memory
  TORCH="ckpt:runs/bc1/best.pt,ckpt:runs/ppo_baseline/last.pt"
  mahjong-eloworld --bots "all,nets,$TORCH" --seeds 20 --workers 4 -o eloworld/full
fi
echo "== done $(date)"
