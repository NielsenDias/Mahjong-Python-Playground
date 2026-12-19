"""Precomputed per-suit tables for shanten and agari (#25, #26).

Every suit is identified by a base-5 key ``sum(count[i] * 5**i)`` over its 9 tile types
(7 for honors). For each key with at most 14 tiles we store a 10-vector ``d``:

    d[j]     = tiles needed to turn this suit into exactly ``j`` melds        (j = 0..4)
    d[5 + j] = tiles needed to turn this suit into ``j`` melds + one pair

("tiles needed" = ``sum(max(0, target_i - count_i))`` minimised over targets; surplus
tiles are free since they get discarded). Shanten combines the four suit vectors with a
min-plus convolution (tomohxx/shanten-number). Vectors are interned, so the table is a
flat list of references to a few thousand shared tuples.

Tables are generated with numpy (~1 s) and cached in ``~/.cache/mahjong_playground``.
"""

import itertools
import os
import pickle
from pathlib import Path

INF = 99
MAX_SUIT_TILES = 14
CACHE_VERSION = 3


def _cache_dir() -> Path:
    base = os.environ.get("MAHJONG_PLAYGROUND_CACHE")
    return Path(base) if base else Path.home() / ".cache" / "mahjong_playground"


def _targets(n: int, honors: bool, melds: int, pair: bool) -> list[tuple[int, ...]]:
    """All count vectors made of exactly ``melds`` melds (+ a pair) within one suit."""
    kinds = [tuple(3 if k == i else 0 for k in range(n)) for i in range(n)]  # triplets
    if not honors:
        kinds += [tuple(1 if i <= k <= i + 2 else 0 for k in range(n)) for i in range(n - 2)]
    out = set()
    for combo in itertools.combinations_with_replacement(kinds, melds):
        base = [sum(c[k] for c in combo) for k in range(n)]
        if pair:
            for p in range(n):
                t = base.copy()
                t[p] += 2
                if max(t) <= 4:
                    out.add(tuple(t))
        elif max(base, default=0) <= 4:
            out.add(tuple(base))
    return list(out)


def _distance_grid(n: int, targets):
    """d(c) = min over targets t of sum(max(0, t_i - c_i)) for every c in {0..4}^n."""
    import numpy as np

    grid = np.full((5,) * n, INF, dtype=np.int16)
    for t in targets:
        grid[t] = 0
    cost = np.array([[max(0, t - c) for t in range(5)] for c in range(5)], dtype=np.int16)
    # separable min-plus transform, one axis at a time
    for axis in range(n):
        g = np.moveaxis(grid, axis, 0)
        new = np.stack(
            [np.min(g + cost[c].reshape((5,) + (1,) * (n - 1)), axis=0) for c in range(5)]
        )
        grid = np.moveaxis(new, 0, axis)
    return grid


def _build_suit_table(n: int, honors: bool) -> list:
    import numpy as np

    grids = [_distance_grid(n, _targets(n, honors, j, p)) for p in (False, True) for j in range(5)]
    # numpy C-order puts the first axis most significant; our key has digit i weight 5**i,
    # so transpose to make axis 0 least significant.
    flat = np.stack([g.transpose().reshape(-1) for g in grids], axis=1)  # (5**n, 10)
    totals = np.zeros(5**n, dtype=np.int16)
    idx = np.arange(5**n)
    for i in range(n):
        totals += (idx // 5**i) % 5
    flat = np.minimum(flat, INF)
    interned: dict[tuple, tuple] = {}
    table: list = [None] * 5**n
    for key in np.nonzero(totals <= MAX_SUIT_TILES)[0].tolist():
        v = tuple(flat[key].tolist())
        table[key] = interned.setdefault(v, v)
    return table


def _agari_table(table: list) -> list[int]:
    """1 if the suit is complete melds, 8 if complete melds + pair, else 0.

    A hand is agari iff the four suit values sum to exactly 11 (8 + 1 + 1 + 1).
    """
    out = [0] * len(table)
    for key, v in enumerate(table):
        if v is None:
            continue
        total = _total(key)
        if total % 3 == 0 and v[total // 3] == 0:
            out[key] = 1
        elif total % 3 == 2 and v[5 + total // 3] == 0:
            out[key] = 8
    return out


def _meta_table(n: int, table: list, honors: bool) -> list:
    """Per key: (pairs, kinds, yaochuu kinds, has yaochuu pair) for chiitoitsu/kokushi."""
    yao = range(n) if honors else (0, n - 1)
    out: list = [None] * len(table)
    interned: dict[tuple, tuple] = {}
    for key, v in enumerate(table):
        if v is None:
            continue
        c = [(key // 5**i) % 5 for i in range(n)]
        m = (
            sum(x >= 2 for x in c),
            sum(x > 0 for x in c),
            sum(c[i] > 0 for i in yao),
            int(any(c[i] >= 2 for i in yao)),
        )
        out[key] = interned.setdefault(m, m)
    return out


def _total(key: int) -> int:
    s = 0
    while key:
        s += key % 5
        key //= 5
    return s


def _load_or_build():
    path = _cache_dir() / f"tables_v{CACHE_VERSION}.pkl"
    if path.exists():
        with path.open("rb") as f:
            return pickle.load(f)
    suit = _build_suit_table(9, honors=False)
    honor = _build_suit_table(7, honors=True)
    data = (
        suit,
        honor,
        _agari_table(suit),
        _agari_table(honor),
        _meta_table(9, suit, honors=False),
        _meta_table(7, honor, honors=True),
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")  # unique per process; replace() is atomic
    with tmp.open("wb") as f:
        pickle.dump(data, f, protocol=pickle.HIGHEST_PROTOCOL)
    tmp.replace(path)
    return data


SUIT_TABLE, HONOR_TABLE, SUIT_AGARI, HONOR_AGARI, SUIT_META, HONOR_META = _load_or_build()
