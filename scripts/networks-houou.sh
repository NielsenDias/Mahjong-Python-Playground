#!/usr/bin/env bash
# Network ladder, part 2 (design: docs/superpowers/specs/2026-12-22-network-ladder-design.md):
# the website's review network (heuristic clone), small Houou networks fading into the BC
# one, a dozen style networks and the owner's "plays like you" network, then placement.
# Houou-trained networks go to train/nets_app/ (full app only: Tenhou's terms); the
# personal network stays in runs/you/ (not packaged). Resumable like scripts/networks.sh.
#
#   systemd-run --user --unit=mj-networks-houou --collect scripts/networks-houou.sh
set -u
cd "$(dirname "$0")/.."
. .venv/bin/activate
mkdir -p logs data/fab data/styles runs/ladder runs/fade runs/styles runs/you \
  src/mahjong_playground/train/nets src/mahjong_playground/train/nets_app
exec >> logs/networks.log 2>&1
NETS=src/mahjong_playground/train/nets
APP=src/mahjong_playground/train/nets_app
BC=runs/bc1/best.pt
MIN_FREE_MB=${MIN_FREE_MB:-1500}

while systemctl --user is-active --quiet mj-networks; do sleep 60; done  # one job at a time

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
      pkill -f "mahjong-bc train" ; pkill -f "bin/mahjong-eloworld"
    fi
  done ) &
WATCH=$!
trap 'kill $WATCH 2>/dev/null' EXIT

# train OUT_DIR DATA [mahjong-bc train options...]: skipped once OUT_DIR/done exists
train() {
  local out=$1 data=$2; shift 2
  [ -f "$out/done" ] && return 0
  rm -rf "$out"
  wait_for_memory
  mahjong-bc train "$data" -o "$out" --workers 2 --threads 4 --buffer 16384 "$@" &&
    touch "$out/done"
}

echo "== part 2 start $(date)"

# 1. the website's review network: a flawless clone of the heuristic bot
if [ ! -f "$NETS/heuristic-clone.npz" ]; then
  echo "== heuristic-clone $(date)"
  [ -f data/fab/heuristic-clone.npz ] || {
    mahjong-bc fabricate heuristic-clone -o data/fab/heuristic-clone.tmp.npz --games 30000 \
      --workers 4 && mv data/fab/heuristic-clone.tmp.npz data/fab/heuristic-clone.npz; }
  train runs/ladder/heuristic-clone data/fab/heuristic-clone.npz --steps 20000 \
    --channels 48 --blocks 3 --hidden 256 &&
    python -m mahjong_playground.train.teacher export heuristic-clone \
      runs/ladder/heuristic-clone/best.pt "$NETS/heuristic-clone.npz"
fi

# 2. small Houou networks (fade into the BC network): name channels blocks hidden steps
fade() {
  local name=houou-$1
  [ -f "$APP/$name.npz" ] && return 0
  echo "== $name $(date)"
  train "runs/fade/$name" data/houou0.npz --steps "$5" --channels "$2" --blocks "$3" \
    --hidden "$4" &&
    python -m mahjong_playground.train.export_npz "runs/fade/$name/best.pt" "$APP/$name.npz" \
      --label "Network: Houou small ($1)" \
      --desc "A small network behaviour-cloned on Tenhou Houou games ($2 channels, $3 blocks, $4 hidden): a lighter copy of the Houou network."
}
fade xs 16 1 64 15000
fade s 24 2 96 15000
fade m 32 2 128 20000
fade l 40 3 192 25000

# 3. style networks: the Houou network fine-tuned on seat-games of one style
echo "== style datasets $(date)"
wait_for_memory
python -m mahjong_playground.train.styles build data/houou0.npz -o data/styles
for f in data/styles/style-*.npz; do
  name=$(basename "$f" .npz)
  [ -f "$APP/$name.npz" ] && continue
  echo "== $name $(date)"
  train "runs/styles/$name" "$f" --resume "$BC" --steps 3000 --lr 2e-4 --eval-every 500 &&
    python -m mahjong_playground.train.styles export "$name" "runs/styles/$name/best.pt" \
      "$APP/$name.npz"
done

# 4. "plays like you" (the owner's Riichi City games; kept local, not packaged)
if [ -d data/riichicity ] && [ ! -f runs/you/you.npz ]; then
  echo "== you $(date)"
  [ -f data/you.npz ] || python -m mahjong_playground.train.styles player data/riichicity \
    -o data/you.npz
  train runs/you/train data/you.npz --resume "$BC" --steps 300 --batch 256 --lr 1e-4 \
    --eval-every 50 --buffer 4096 &&
    python -m mahjong_playground.train.export_npz runs/you/train/last.pt runs/you/you.npz \
      --label "Network: plays like you" \
      --desc "The Houou network fine-tuned on your own Riichi City games."
fi

# 5. placement in Elo World (cached games are reused; only new pairings play)
if [ "${SKIP_PLACEMENT:-0}" != 1 ]; then
  echo "== placement $(date)"
  wait_for_memory
  YOU=""
  [ -f runs/you/you.npz ] && YOU=",net:runs/you/you.npz"
  mahjong-eloworld --bots "all,nets,ckpt:runs/bc1/best.pt,ckpt:runs/ppo_baseline/last.pt$YOU" \
    --seeds 20 --workers 4 -o eloworld/full
fi
echo "== part 2 done $(date)"
