"""Who a wall favours, also when only part of it is known (#132).

``round_favour`` gives, for one round's wall, the per-seat starting stats of
:func:`~.wall_analysis.analyze_wall` and the **wall favour**: each seat's win share when
four native heuristic bots play the round on this wall with a 10% chance of a random
discard at each own turn (the Play tab's "Wall favours", ``odds.compute(reshuffle=False,
eps=0.1)``). A game log shows only the tiles that were dealt, drawn or turned over; the
other positions are filled at random 32 times (8 playouts each) and the results
averaged, so the number then mostly reflects the starting hands and the known draws.

``fair_deal_test`` checks a series of starting hands (one account over many rounds)
against fair shuffles: are the starting shanten lower (or higher) than chance gives?
"""

from __future__ import annotations

import random
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from . import odds
from .config import RuleConfig
from .hand import shanten, suit_keys
from .wall_analysis import analyze_wall, wall_for_seed

FILLS = 32
FILL_PLAYOUTS = 8
FULL_PLAYOUTS = 256
EPS = 0.1


def fill_unknown(wall: list[int], known: list[bool], rng: random.Random) -> list[int]:
    """``wall`` with the tile ids at unknown positions shuffled among those positions."""
    idx = [i for i in range(136) if not known[i]]
    ids = [wall[i] for i in idx]
    rng.shuffle(ids)
    out = list(wall)
    for i, t in zip(idx, ids, strict=True):
        out[i] = t
    return out


def round_favour(setup: dict, rules: RuleConfig, known: list[bool] | None = None,
                 seed: int = 0, threads: int = 4) -> dict:  # fmt: skip
    """Starting stats and wall favour of one round (``setup``: a ``GameLog.rounds`` entry:
    ``wall, dealer, round_wind, scores, honba, sticks``)."""
    wall = setup["wall"]
    n_known = 136 if known is None else sum(known)
    out = {"seats": analyze_wall(wall, True, setup["dealer"]), "known": n_known, "favour": None}
    if not odds.available():
        return out
    pos = {"rules": rules, "wall": list(wall), "round_wind": setup["round_wind"],
           "dealer": setup["dealer"], "scores": list(setup["scores"]),
           "honba": setup["honba"], "sticks": setup["sticks"], "actions": []}  # fmt: skip
    kw = {"reshuffle": False, "eps": EPS, "full_game": False, "threads": threads}
    if n_known == 136:
        r = odds.compute(pos, n=FULL_PLAYOUTS, seed=seed, **kw)
        out["favour"] = {"win": list(r["win"]), "draw": r["draw"], "n": r["n"]}
        return out
    rng = random.Random(seed)
    fills = [fill_unknown(wall, known, rng) for _ in range(FILLS)]
    kw["threads"] = 1  # the core releases the GIL: one fill per pool thread instead

    def one(i: int) -> dict:
        return odds.compute(dict(pos, wall=fills[i]), n=FILL_PLAYOUTS, seed=seed * FILLS + i,
                            **kw)  # fmt: skip

    if threads <= 1:  # also the browser build: Pyodide can't start threads (#129)
        results = [one(i) for i in range(FILLS)]
    else:
        with ThreadPoolExecutor(threads) as pool:
            results = list(pool.map(one, range(FILLS)))
    win, draw, n = [0.0] * 4, 0.0, 0
    for r in results:
        win = [w + x * r["n"] for w, x in zip(win, r["win"], strict=True)]
        draw += r["draw"] * r["n"]
        n += r["n"]
    out["favour"] = {"win": [w / n for w in win], "draw": draw / n, "n": n}
    return out


@lru_cache(maxsize=4)
def _null(n: int, seed: int) -> tuple[int, ...]:
    out: list[int] = []
    i = 0
    while len(out) < n:
        wall = wall_for_seed(seed * 1_000_003 + i)
        i += 1
        for p in range(4):
            c = [0] * 34
            for tid in wall[13 * p : 13 * p + 13]:
                c[tid >> 2] += 1
            out.append(shanten(c, suit_keys(c)))
    return tuple(out[:n])


def start_shanten_null(n: int = 20000, seed: int = 0) -> list[int]:
    """Starting shanten of ``n`` fair dealt hands (four seats per shuffled wall; cached)."""
    return list(_null(n, seed))


def fair_deal_test(shantens: list[int], seed: int = 0) -> dict:
    """Are these starting shanten better or worse than fair shuffles give?

    Exact tails of the sum of ``k`` independent draws from the fair distribution
    (``start_shanten_null``), by convolution. ``p_better``: chance of a sum this low or
    lower; ``p_worse``: this high or higher."""
    null = start_shanten_null(seed=seed)
    # add-one smoothing over 0..6 shanten: a dealt tenpai is rare, never impossible
    top = 6
    pmf = [(null.count(v) + 1) / (len(null) + top + 1) for v in range(top + 1)]
    k = len(shantens)
    dist = [1.0]
    for _ in range(k):
        nxt = [0.0] * (len(dist) + top)
        for s, ps in enumerate(dist):
            if ps:
                for v, pv in enumerate(pmf):
                    nxt[s + v] += ps * pv
        dist = nxt
    total = sum(shantens)
    fair_mean = sum(v * p for v, p in enumerate(pmf))
    return {"rounds": k, "mean": total / k if k else 0.0, "fair_mean": fair_mean,
            "p_better": min(1.0, sum(dist[: total + 1])),
            "p_worse": min(1.0, sum(dist[min(total, len(dist)):]))}  # fmt: skip
