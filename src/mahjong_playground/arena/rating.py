"""Ratings from game records.

A four-player table is decomposed into its pairwise placements: whoever finished higher
"beat" the other (copies of the same bot at one table are not compared). The pairwise
win counts are fitted with a Bradley-Terry model (order-independent, unlike sequential
Elo updates) and reported on the Elo scale: a 400-point gap = 10:1 odds of placing
higher. Confidence intervals come from bootstrapping over games.
"""

import numpy as np

ELO_MEAN = 1500.0


def pairwise(records: list[dict], bots: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """``W[i, j]`` = times bot i placed above bot j; also the per-pair point sums
    ``P[i, j]`` = sum of (i's final points - j's final points) over those comparisons."""
    idx = {b: i for i, b in enumerate(bots)}
    n = len(bots)
    W = np.zeros((n, n))
    P = np.zeros((n, n))
    for rec in records:
        seats, ranking, pts = rec["seats"], rec["ranking"], rec["points"]
        place = [0] * 4
        for r, p in enumerate(ranking):
            place[p] = r
        for p in range(4):
            i = idx.get(seats[p])
            if i is None:
                continue
            for q in range(4):
                j = idx.get(seats[q])
                if j is None or j == i or place[p] >= place[q]:
                    continue
                W[i, j] += 1
                P[i, j] += pts[p] - pts[q]
                P[j, i] += pts[q] - pts[p]
    return W, P


def _events(records: list[dict], bots: list[str]):
    idx = {b: i for i, b in enumerate(bots)}
    g, wi, li = [], [], []
    for k, rec in enumerate(records):
        seats, ranking = rec["seats"], rec["ranking"]
        ids = [idx.get(seats[p]) for p in ranking]  # first place first
        for a in range(4):
            for b in range(a + 1, 4):
                if ids[a] is not None and ids[b] is not None and ids[a] != ids[b]:
                    g.append(k)
                    wi.append(ids[a])
                    li.append(ids[b])
    return np.array(g, dtype=np.int64), np.array(wi, dtype=np.int64), np.array(li, dtype=np.int64)


def bradley_terry(W: np.ndarray, prior: float = 0.5, iters: int = 2000, tol: float = 1e-9):
    """MM fit of Bradley-Terry strengths; returns Elo-scale ratings (mean ELO_MEAN).

    ``prior`` adds that many virtual wins each way to every pair that met, which keeps
    winless / unbeaten bots finite.
    """
    n = W.shape[0]
    if n == 0:
        return np.zeros(0)
    N = W + W.T
    met = N > 0
    Wp = W + prior * met
    Np = Wp + Wp.T
    wins = Wp.sum(1)
    p = np.ones(n)
    for _ in range(iters):
        denom = (Np / (p[:, None] + p[None, :])).sum(1)
        new = np.where(denom > 0, wins / np.maximum(denom, 1e-300), p)
        new /= np.exp(np.log(new).mean())
        if np.max(np.abs(new - p)) < tol:
            p = new
            break
        p = new
    elo = 400 * np.log10(p)
    return elo - elo.mean() + ELO_MEAN


def ratings(
    records: list[dict], bots: list[str], bootstrap: int = 100, seed: int = 0
) -> dict[str, dict]:
    """``{bot: {"elo", "lo", "hi"}}`` with a 95% bootstrap interval."""
    W, _ = pairwise(records, bots)
    elo = bradley_terry(W)
    out = {b: {"elo": float(elo[i]), "lo": float(elo[i]), "hi": float(elo[i])}
           for i, b in enumerate(bots)}  # fmt: skip
    if bootstrap and records:
        rng = np.random.default_rng(seed)
        g, wi, li = _events(records, bots)  # sparse: one row per (game, winner, loser)
        n, m = len(bots), len(records)
        samples = []
        for _ in range(bootstrap):
            weight = np.bincount(rng.integers(0, m, m), minlength=m)[g]
            Wb = np.zeros((n, n))
            np.add.at(Wb, (wi, li), weight)
            samples.append(bradley_terry(Wb, iters=500))
        lo, hi = np.percentile(np.stack(samples), [2.5, 97.5], axis=0)
        for i, b in enumerate(bots):
            out[b]["lo"], out[b]["hi"] = float(lo[i]), float(hi[i])
    return out


def matrix(records: list[dict], bots: list[str]) -> dict:
    """Head-to-head: ``share[i][j]`` = fraction of i-vs-j comparisons won by i (None if
    they never met); ``games[i][j]`` = comparisons; ``points[i][j]`` = i's mean point
    margin over j."""
    W, P = pairwise(records, bots)
    N = W + W.T
    with np.errstate(invalid="ignore", divide="ignore"):
        share = np.where(N > 0, W / N, np.nan)
        margin = np.where(N > 0, P / N, np.nan)

    def clean(m):
        return [[None if np.isnan(x) else round(float(x), 4) for x in row] for row in m]

    return {"bots": bots, "share": clean(share), "points": clean(margin),
            "games": N.astype(int).tolist()}  # fmt: skip
