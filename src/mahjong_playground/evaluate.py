"""Evaluate an agent against fixed opponents over a fixed seed set (#52).

Every seed is played four times with the candidate rotated through all seats (the
opponents fill the other seats), which removes seat/dealer bias.

    python -m mahjong_playground.evaluate --agent random --opponent heuristic --seeds 25
"""

import argparse
from collections.abc import Callable, Iterable

from .agents import Agent, HeuristicAgent, RandomAgent, RuleBasedAgent
from .config import DEFAULT_RULES, RuleConfig
from .engine import WIN_KINDS
from .runner import Table


def evaluate(
    make_agent: Callable[[int], Agent],
    make_opponent: Callable[[int], Agent] = lambda seed: HeuristicAgent(),
    seeds: Iterable[int] = range(25),
    rules: RuleConfig = DEFAULT_RULES,
) -> dict:
    """Return average rank, rank distribution, final points and per-round rates."""
    ranks = [0, 0, 0, 0]
    points = 0.0
    games = rounds = wins = deal_ins = riichi_rounds = 0
    for seed in seeds:
        for seat in range(4):
            agents = [
                make_agent(seed) if p == seat else make_opponent(seed * 4 + p) for p in range(4)
            ]
            t = Table(agents, rules, seed)
            t.play()
            g = t.game
            games += 1
            ranks[g.ranking.index(seat)] += 1
            points += g.final_points[seat]
            for _w, _k, _h, r in g.history:
                rounds += 1
                if r.kind in WIN_KINDS:
                    if seat in r.winners:
                        wins += 1
                    if r.loser == seat:
                        deal_ins += 1
            riichi_rounds += sum(1 for x in t.log.actions if x >> 7 == seat and x & 127 == 37)
    return {
        "games": games,
        "avg_rank": sum((i + 1) * n for i, n in enumerate(ranks)) / games,
        "ranks": [n / games for n in ranks],
        "avg_points": points / games,
        "win_rate": wins / rounds,
        "deal_in_rate": deal_ins / rounds,
        "riichi_rate": riichi_rounds / rounds,
    }


AGENTS = {
    "random": lambda s: RandomAgent(s),
    "heuristic": lambda s: HeuristicAgent(),
    "tsumogiri": lambda s: RuleBasedAgent(tsumogiri=True, seed=s),
    "caller": lambda s: RuleBasedAgent("both", "honors", seed=s),
}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--agent", choices=AGENTS, default="random")
    ap.add_argument("--opponent", choices=AGENTS, default="heuristic")
    ap.add_argument("--seeds", type=int, default=25, help="number of seeds (x4 games)")
    ap.add_argument("--first-seed", type=int, default=0)
    args = ap.parse_args(argv)
    seeds = range(args.first_seed, args.first_seed + args.seeds)
    res = evaluate(AGENTS[args.agent], AGENTS[args.opponent], seeds)
    for k, v in res.items():
        print(f"{k:>13}: {[round(x, 3) for x in v] if isinstance(v, list) else round(v, 3)}")


if __name__ == "__main__":
    main()
