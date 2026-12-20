"""Statistics over logged games (#53).

    python -m mahjong_playground.stats logs/*.json --csv stats.csv
    python -m mahjong_playground.stats --play 20 --agents heuristic,random,caller,tsumogiri

Per seat and game: rank, final points, rounds, wins (tsumo), deal-ins, riichi, rounds
with at least one call, and points won. ``aggregate`` groups by agent name.
"""

import argparse
import csv
import sys
from collections.abc import Iterable

from .actions import CHI_HIGH, CHI_LOW, CHI_MID, DAIMINKAN, PON
from .engine import WIN_KINDS
from .log import GameLog

CALLS = frozenset((CHI_LOW, CHI_MID, CHI_HIGH, PON, DAIMINKAN))
FIELDS = ["agent", "games", "rounds", "avg_rank", "rank_1", "rank_2", "rank_3", "rank_4",
          "avg_points", "win_rate", "tsumo_rate", "deal_in_rate", "riichi_rate", "call_rate",
          "avg_win_value"]  # fmt: skip


EXTRA = ("dealer_rounds", "dealer_wins", "draws", "tenpai_draws", "riichi_wins",
         "riichi_deal_ins", "open_wins", "dama_wins", "deal_in_points", "tsumo_paid",
         "win_turns", "win_han", "mangan_wins", "yakuman_wins", "busted")  # fmt: skip


def yaku_name(y: str) -> str:
    """Group yaku labels: ``Dora 2`` -> ``Dora``, ``Yakuhai (haku)`` -> ``Yakuhai``."""
    y = y.split(" (")[0]
    head, _, tail = y.rpartition(" ")
    return head if head and tail.isdigit() else y


class StatsTracker:
    """Per-seat counters fed action by action (live from :class:`~.runner.Table` or by
    replaying a log): call :meth:`before` and :meth:`after` around every ``step``."""

    __slots__ = ("rows", "called", "riichi", "_melds", "_dealer", "_turns")

    def __init__(self, names) -> None:
        self.rows = [{"agent": names[p] if p < len(names) else f"seat{p}", "seat": p,
                      "rounds": 0, "wins": 0, "tsumo": 0, "deal_ins": 0, "riichi": 0,
                      "called_rounds": 0, "win_points": 0, **dict.fromkeys(EXTRA, 0),
                      "yaku": {}} for p in range(4)]  # fmt: skip
        self.called = [False] * 4
        self.riichi = [False] * 4

    def before(self, st, p: int, a: int) -> None:
        self._melds = len(st.melds[p]) if a in CALLS else -1
        self._dealer = st.dealer
        self._turns = [len(d) for d in st.discards]

    def after(self, st, p: int, r) -> None:
        rows, called, riichi = self.rows, self.called, self.riichi
        if r is None:
            if self._melds >= 0 and len(st.melds[p]) > self._melds:
                called[p] = True
            for q in range(4):  # a declaration counts once it is accepted
                if st.riichi[q]:
                    riichi[q] = True
            return
        dealer, turns = self._dealer, self._turns
        for q in range(4):
            row = rows[q]
            row["rounds"] += 1
            row["called_rounds"] += called[q]
            row["riichi"] += riichi[q]
        rows[dealer]["dealer_rounds"] += 1
        if r.kind in WIN_KINDS:
            for w, hand in zip(r.winners, r.hands or [None] * len(r.winners), strict=False):
                row = rows[w]
                row["wins"] += 1
                row["tsumo"] += r.kind == "tsumo"
                row["win_points"] += r.deltas[w]
                row["dealer_wins"] += w == dealer
                row["riichi_wins"] += riichi[w]
                row["open_wins"] += called[w] and not riichi[w]
                row["dama_wins"] += not called[w] and not riichi[w]
                row["win_turns"] += turns[w]
                if hand:
                    row["win_han"] += hand["han"] or 0
                    lvl = hand.get("yaku_level") or ""
                    row["mangan_wins"] += bool(lvl)
                    row["yakuman_wins"] += "yakuman" in lvl
                    for y in {yaku_name(y) for y in hand["yaku"]}:
                        row["yaku"][y] = row["yaku"].get(y, 0) + 1
            if r.loser >= 0:
                rows[r.loser]["deal_ins"] += 1
                rows[r.loser]["riichi_deal_ins"] += riichi[r.loser]
                rows[r.loser]["deal_in_points"] -= r.deltas[r.loser]
            elif r.kind == "tsumo":
                for q in range(4):
                    if q not in r.winners:
                        rows[q]["tsumo_paid"] -= r.deltas[q]
        elif r.kind == "ryuukyoku":
            for q in range(4):
                rows[q]["draws"] += 1
                rows[q]["tenpai_draws"] += q in r.tenpai
        self.called = [False] * 4
        self.riichi = [False] * 4

    def finish(self, g) -> list[dict]:
        if g.over:
            for q in range(4):
                self.rows[q]["rank"] = g.ranking.index(q) + 1
                self.rows[q]["points"] = g.final_points[q]
                self.rows[q]["busted"] = int(g.state.scores[q] < 0)
        return self.rows


def game_stats(log: GameLog) -> list[dict]:
    """Replay one log and return a stats dict per seat.

    Besides the :data:`FIELDS` counters each row has the :data:`EXTRA` counters and a
    ``yaku`` dict (grouped yaku name -> winning hands containing it).
    """
    g = log.new_game()
    st = g.state
    tr = StatsTracker(log.agents)
    for x in log.actions:
        p, a = x >> 7, x & 127
        tr.before(st, p, a)
        tr.after(st, p, g.step(p, a))
    return tr.finish(g)


_COUNTERS = ("rounds", "wins", "tsumo", "deal_ins", "riichi", "called_rounds", "win_points")
_EMPTY = dict.fromkeys(_COUNTERS, 0) | {"games": 0, "points": 0.0}


def aggregate(logs: Iterable[GameLog]) -> list[dict]:
    """Per-agent aggregates over complete games (see :data:`FIELDS`)."""
    acc: dict[str, dict] = {}
    for log in logs:
        for row in game_stats(log):
            if "rank" not in row:
                continue  # unfinished game
            a = acc.get(row["agent"])
            if a is None:
                a = acc[row["agent"]] = dict(_EMPTY, ranks=[0, 0, 0, 0])
            a["games"] += 1
            a["ranks"][row["rank"] - 1] += 1
            a["points"] += row["points"]
            for k in _COUNTERS:
                a[k] += row[k]
    out = []
    for name, a in sorted(acc.items()):
        n, rounds = a["games"], max(a["rounds"], 1)
        out.append({
            "agent": name,
            "games": n,
            "rounds": a["rounds"],
            "avg_rank": sum((i + 1) * k for i, k in enumerate(a["ranks"])) / n,
            **{f"rank_{i + 1}": a["ranks"][i] / n for i in range(4)},
            "avg_points": a["points"] / n,
            "win_rate": a["wins"] / rounds,
            "tsumo_rate": a["tsumo"] / rounds,
            "deal_in_rate": a["deal_ins"] / rounds,
            "riichi_rate": a["riichi"] / rounds,
            "call_rate": a["called_rounds"] / rounds,
            "avg_win_value": a["win_points"] / a["wins"] if a["wins"] else 0.0,
        })  # fmt: skip
    return out


def write_csv(rows: list[dict], path: str) -> None:
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def write_parquet(rows: list[dict], path: str) -> None:
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as e:  # pragma: no cover - optional dependency
        raise SystemExit("parquet export needs pyarrow: pip install pyarrow") from e
    pq.write_table(pa.Table.from_pylist(rows), path)


def _play(n: int, names: list[str], first_seed: int) -> list[GameLog]:
    from .evaluate import AGENTS
    from .runner import play_game

    logs = []
    for seed in range(first_seed, first_seed + n):
        # rotate seats so every agent plays every seat
        order = names[seed % 4 :] + names[: seed % 4]
        _g, log = play_game([AGENTS[a](seed * 4 + i) for i, a in enumerate(order)], seed=seed)
        log.agents = order  # use the CLI names
        logs.append(log)
    return logs


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("logs", nargs="*", help="game log JSON files")
    ap.add_argument("--play", type=int, default=0, help="play N new games instead")
    ap.add_argument("--agents", default="heuristic,random,caller,tsumogiri")
    ap.add_argument("--first-seed", type=int, default=0)
    ap.add_argument("--save-logs", help="directory to save played logs")
    ap.add_argument("--csv")
    ap.add_argument("--parquet")
    args = ap.parse_args(argv)
    if args.play:
        names = args.agents.split(",")
        if len(names) != 4:
            raise SystemExit("--agents needs 4 comma-separated names")
        logs = _play(args.play, names, args.first_seed)
        if args.save_logs:
            import os

            os.makedirs(args.save_logs, exist_ok=True)
            for log in logs:
                log.save(os.path.join(args.save_logs, f"game_{log.seed}.json"))
    else:
        if not args.logs:
            ap.error("give log files or --play N")
        logs = [GameLog.load(p) for p in args.logs]
    rows = aggregate(logs)
    w = csv.DictWriter(sys.stdout, fieldnames=FIELDS)
    w.writeheader()
    for r in rows:
        w.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})
    if args.csv:
        write_csv(rows, args.csv)
    if args.parquet:
        write_parquet(rows, args.parquet)


if __name__ == "__main__":
    main()
