"""Wall analysis: how favorable a wall is to each seat, and shuffle bias checks (#54).

    python -m mahjong_playground.wall_analysis --seeds 500
    python -m mahjong_playground.wall_analysis --seed 42        # one wall in detail

Per seat (relative to the dealer, 0 = East):

- starting shanten and ukeire of the 13 dealt tiles, dora held;
- draws to tenpai in "solitaire": the seat plays alone on its own draws (every 4th
  live-wall tile, no calls) with a greedy shanten/ukeire discard policy. It measures
  how good the seat's tiles are, independent of the other players.

``shuffle_uniformity`` checks that every tile type is equally likely at every wall
position (chi-square over many shuffles).
"""

import argparse
import math

from .engine import DORA_INDICATORS, HAND_SIZE, LIVE_START
from .hand import TYPE_SUIT, TYPE_WEIGHT, shanten, suit_keys
from .rng import SplitMix64

MAX_DRAWS = 18  # the live wall gives each seat 17-18 draws


def _ukeire(c, k, s0: int) -> int:
    n = 0
    for t in range(34):
        left = 4 - c[t]
        if left <= 0:
            continue
        s, w = TYPE_SUIT[t], TYPE_WEIGHT[t]
        c[t] += 1
        k[s] += w
        if shanten(c, k) < s0:
            n += left
        c[t] -= 1
        k[s] -= w
    return n


def _best_discard(c, k) -> int:
    """Discard minimizing shanten; ukeire breaks ties (computed only for the tied)."""
    cands = []
    best = 99
    for t in range(34):
        if not c[t]:
            continue
        s, w = TYPE_SUIT[t], TYPE_WEIGHT[t]
        c[t] -= 1
        k[s] -= w
        sh = shanten(c, k)
        c[t] += 1
        k[s] += w
        if sh < best:
            best, cands = sh, [t]
        elif sh == best:
            cands.append(t)
    if len(cands) == 1 or best < 0:
        return cands[0]
    top, choice = -1, cands[0]
    for t in cands:
        s, w = TYPE_SUIT[t], TYPE_WEIGHT[t]
        c[t] -= 1
        k[s] -= w
        u = _ukeire(c, k, best)
        c[t] += 1
        k[s] += w
        if u > top:
            top, choice = u, t
    return choice


def seat_draws(wall: list[int], rel: int) -> list[int]:
    """Tile ids drawn by the seat ``rel`` places after the dealer, if nobody calls."""
    return [wall[i] for i in range(LIVE_START + rel, LIVE_START + 70, 4)]


def analyze_wall(wall: list[int], solitaire: bool = True, dealer: int = 0) -> list[dict]:
    """Per-seat stats for one wall (engine layout: seat p is dealt wall[13p : 13p + 13],
    the dealer draws first)."""
    ind = wall[DORA_INDICATORS[0]] >> 2
    if ind < 27:
        dora = ind - ind % 9 + (ind % 9 + 1) % 9
    else:
        dora = 27 + (ind - 26) % 4 if ind < 31 else 31 + (ind - 30) % 3
    out = []
    for p in range(4):
        rel = (p - dealer) % 4
        hand = wall[HAND_SIZE * p : HAND_SIZE * (p + 1)]
        c = [0] * 34
        for tid in hand:
            c[tid >> 2] += 1
        k = suit_keys(c)
        s0 = shanten(c, k)
        row = {
            "seat": p,
            "rel": rel,
            "shanten": s0,
            "ukeire": _ukeire(c, k, s0),
            "dora": c[dora] + sum(1 for tid in hand if tid in (16, 52, 88)),
        }
        if solitaire:
            draws = -1
            if s0 <= 0:
                draws = 0
            else:
                for i, tid in enumerate(seat_draws(wall, rel)[:MAX_DRAWS]):
                    t = tid >> 2
                    c[t] += 1
                    k[TYPE_SUIT[t]] += TYPE_WEIGHT[t]
                    d = _best_discard(c, k)
                    c[d] -= 1
                    k[TYPE_SUIT[d]] -= TYPE_WEIGHT[d]
                    if shanten(c, k) <= 0:
                        draws = i + 1
                        break
            row["draws_to_tenpai"] = draws  # -1: not reached
        out.append(row)
    return out


def wall_for_seed(seed: int) -> list[int]:
    """The first-round wall of ``Game(seed=seed)``."""
    w = list(range(136))
    SplitMix64(seed).shuffle(w)
    return w


def batch(seeds, solitaire: bool = True) -> list[dict]:
    """Mean stats per dealer-relative seat over many walls (with standard errors)."""
    sums = [dict.fromkeys(("shanten", "ukeire", "dora", "draws", "reached", "sq"), 0.0)
            for _ in range(4)]  # fmt: skip
    n = 0
    for seed in seeds:
        n += 1
        for row in analyze_wall(wall_for_seed(seed), solitaire):
            s = sums[row["rel"]]
            s["shanten"] += row["shanten"]
            s["ukeire"] += row["ukeire"]
            s["dora"] += row["dora"]
            if solitaire and row["draws_to_tenpai"] >= 0:
                d = row["draws_to_tenpai"]
                s["draws"] += d
                s["sq"] += d * d
                s["reached"] += 1
    out = []
    for rel, s in enumerate(sums):
        r = {"seat": rel, "walls": n, "shanten": s["shanten"] / n, "ukeire": s["ukeire"] / n,
             "dora": s["dora"] / n}  # fmt: skip
        if solitaire:
            m = s["reached"]
            mean = s["draws"] / m if m else float("nan")
            var = s["sq"] / m - mean * mean if m else float("nan")
            r["tenpai_reached"] = m / n
            r["draws_to_tenpai"] = mean
            r["draws_se"] = math.sqrt(max(var, 0.0) / m) if m else float("nan")
        out.append(r)
    return out


def shuffle_uniformity(n: int = 2000, first_seed: int = 0) -> dict:
    """Chi-square of tile type per wall position over ``n`` shuffles.

    Under a uniform shuffle each of the 136 positions sees each of the 34 types with
    probability 1/34, so the statistic is ~ chi2 with 136 * 33 degrees of freedom.
    Returns the statistic, the degrees of freedom and the z-score.
    """
    counts = [[0] * 34 for _ in range(136)]
    for seed in range(first_seed, first_seed + n):
        for pos, tid in enumerate(wall_for_seed(seed)):
            counts[pos][tid >> 2] += 1
    expected = n / 34
    chi2 = sum((x - expected) ** 2 / expected for row in counts for x in row)
    dof = 136 * 33
    return {"chi2": chi2, "dof": dof, "z": (chi2 - dof) / math.sqrt(2 * dof)}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--seeds", type=int, default=200, help="walls to analyze")
    ap.add_argument("--seed", type=int, help="analyze a single seed in detail")
    ap.add_argument("--no-solitaire", action="store_true", help="skip draws-to-tenpai")
    ap.add_argument("--uniformity", type=int, default=0, help="shuffles for the chi2 check")
    args = ap.parse_args(argv)
    winds = "ESWN"
    if args.seed is not None:
        for r in analyze_wall(wall_for_seed(args.seed), not args.no_solitaire):
            print(winds[r["seat"]], r)
        return
    for r in batch(range(args.seeds), not args.no_solitaire):
        print(
            winds[r["seat"]], {k: round(v, 3) if isinstance(v, float) else v for k, v in r.items()}
        )
    if args.uniformity:
        print("uniformity", shuffle_uniformity(args.uniformity))


if __name__ == "__main__":
    main()
