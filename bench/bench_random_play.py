"""Throughput benchmark: play full rounds with random legal actions.

    python bench/bench_random_play.py --rounds 2000 --seed 0 [--out bench/results/x.json]

The run size is fixed by ``--rounds`` so runtime is bounded and comparable
between commits. Compare the JSON output of a branch against ``main``.
"""

import argparse
import json
import platform
import random
import subprocess
import sys
import time
from pathlib import Path

from mahjong_playground import ROUND_END, GameState, mask_to_list


def play_round(g: GameState, rng: random.Random) -> int:
    """One round where every decision is a uniformly random legal action."""
    g.new_round()
    steps = 0
    choice = rng.choice
    while g.phase != ROUND_END:
        p = g.to_act()[0]
        g.step(p, choice(mask_to_list(g.legal_actions(p))), False)
        steps += 1
    return steps


def git_rev() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rounds", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", type=Path, help="write JSON results here")
    args = ap.parse_args()

    g = GameState(seed=args.seed)
    rng = random.Random(args.seed)
    play_round(g, rng)  # warm-up

    steps = 0
    t0 = time.perf_counter()
    for _ in range(args.rounds):
        steps += play_round(g, rng)
    elapsed = time.perf_counter() - t0

    result = {
        "benchmark": "random_play",
        "commit": git_rev(),
        "python": sys.version.split()[0],
        "implementation": platform.python_implementation(),
        "machine": platform.machine(),
        "rounds": args.rounds,
        "seed": args.seed,
        "steps": steps,
        "seconds": round(elapsed, 4),
        "rounds_per_sec": round(args.rounds / elapsed, 1),
        "steps_per_sec": round(steps / elapsed, 1),
        "us_per_step": round(elapsed / steps * 1e6, 2),
    }
    print(json.dumps(result, indent=2))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
