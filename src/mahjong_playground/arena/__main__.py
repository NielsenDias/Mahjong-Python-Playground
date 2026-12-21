"""Elo World: round-robin every bot against every other and rate them.

    mahjong-eloworld --bots all --seeds 8 -o results/
    mahjong-eloworld --bots tier1,heuristic --tables 200 -o results/
    mahjong-eloworld --list

Head-to-head: for each pair, seats A B A B and B A B A on the same --seeds seeds.
--tables adds random four-bot tables (all rotations). Games are cached in
DIR/games.jsonl, so adding a bot later only plays its new games. The report rates every
cached game (under the same rules) among the listed bots.
"""

import argparse
import json
import os
import sys
import time

from ..config import RuleConfig
from .games import Games
from .match import pair_jobs, rules_key, run, table_jobs
from .registry import BOTS, resolve
from .report import html_report, summarize, text_table


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="mahjong-eloworld", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    ap.add_argument("--bots", default="all", help="comma list, 'all' or 'tierN'")
    ap.add_argument("--seeds", type=int, default=4, help="seeds per pair (x2 games)")
    ap.add_argument("--first-seed", type=int, default=0)
    ap.add_argument("--tables", type=int, default=0, help="random 4-bot tables (x4 games)")
    ap.add_argument("--tonpuusen", action="store_true", help="East-only games (faster)")
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--bootstrap", type=int, default=100)
    ap.add_argument("-o", "--out", default="eloworld")
    ap.add_argument("--list", action="store_true", help="list registered bots and exit")
    args = ap.parse_args(argv)

    if args.list:
        for s in sorted(BOTS.values(), key=lambda s: (s.tier, s.name)):
            print(f"tier {s.tier}  {s.name:<22} {s.desc}")
        return 0
    bots = resolve(args.bots)
    if len(bots) < 2:
        ap.error("need at least two bots")
    rules = RuleConfig(game_length="tonpuusen" if args.tonpuusen else "hanchan")
    seeds = range(args.first_seed, args.first_seed + args.seeds)
    jobs = pair_jobs(bots, seeds) + table_jobs(bots, args.tables, args.first_seed)
    os.makedirs(args.out, exist_ok=True)
    t0 = time.time()

    def progress(done, total):
        if done == total or done % 50 == 0:
            el = time.time() - t0
            eta = el / done * (total - done)
            print(f"\r{done}/{total} games  {el:.0f}s  eta {eta:.0f}s ", end="",
                  file=sys.stderr, flush=True)  # fmt: skip

    cache = os.path.join(args.out, "games.jsonl")
    run(jobs, rules, args.workers, cache, progress, keep=False)  # streams to the cache
    print(file=sys.stderr)
    # every cached game under these rules among the listed bots, not just this run's
    # schedule, so a run with fewer seeds or a new bot never shrinks the data (#126)
    games = Games.from_jsonl(cache, suffix="#" + rules_key(rules)).only(set(bots))
    summary = summarize(games, bots, bootstrap=args.bootstrap)
    with open(os.path.join(args.out, "summary.json"), "w") as f:
        json.dump(summary, f, indent=1)
    with open(os.path.join(args.out, "report.html"), "w") as f:
        f.write(html_report(summary))
    print(text_table(summary))
    print(f"\nreport: {os.path.join(args.out, 'report.html')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
