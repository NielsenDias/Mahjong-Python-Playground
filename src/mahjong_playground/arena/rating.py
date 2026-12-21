"""Ratings from game records.

A four-player table is decomposed into its pairwise placements: whoever finished higher
"beat" the other (copies of the same bot at one table are not compared). The pairwise
win counts are fitted with a Bradley-Terry model (order-independent, unlike sequential
Elo updates) and reported on the Elo scale: a 400-point gap = 10:1 odds of placing
higher. Confidence intervals come from bootstrapping over games.
"""

import numpy as np

from .games import Games, as_games

ELO_MEAN = 1500.0


def _pairs(games: Games, bots: list[str]):
    """Every (game, winner, loser, winner points - loser points) between two different
    listed bots at one table, as arrays."""
    idx = games.index(bots)
    g, wi, li, d = [], [], [], []
    rows = np.arange(len(games))
    for p in range(4):
        for q in range(4):
            if p == q:
                continue
            i, j = idx[:, p], idx[:, q]
            ok = (i >= 0) & (j >= 0) & (i != j) & (games.place[:, p] < games.place[:, q])
            g.append(rows[ok])
            wi.append(i[ok])
            li.append(j[ok])
            d.append(games.points[ok, p] - games.points[ok, q])
    if not g:
        e = np.zeros(0, np.int64)
        return e, e, e, np.zeros(0)
    return np.concatenate(g), np.concatenate(wi), np.concatenate(li), np.concatenate(d)


def pairwise(records, bots: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """``W[i, j]`` = times bot i placed above bot j; also the per-pair point sums
    ``P[i, j]`` = sum of (i's final points - j's final points) over those comparisons.
    ``records``: a list of game records or a :class:`~.games.Games` table."""
    n = len(bots)
    _g, wi, li, d = _pairs(as_games(records), bots)
    W = np.bincount(wi * n + li, minlength=n * n).reshape(n, n).astype(float)
    P = np.bincount(wi * n + li, weights=d, minlength=n * n).reshape(n, n)
    P -= P.T.copy()  # the loser's margin is the winner's, negated
    return W, P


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


def ratings(records, bots: list[str], bootstrap: int = 100, seed: int = 0) -> dict[str, dict]:
    """``{bot: {"elo", "lo", "hi"}}`` with a 95% bootstrap interval."""
    records = as_games(records)
    W, _ = pairwise(records, bots)
    elo = bradley_terry(W)
    out = {b: {"elo": float(elo[i]), "lo": float(elo[i]), "hi": float(elo[i])}
           for i, b in enumerate(bots)}  # fmt: skip
    if bootstrap and records:
        rng = np.random.default_rng(seed)
        g, wi, li, _d = _pairs(records, bots)  # sparse: one row per (game, winner, loser)
        n, m = len(bots), len(records)
        cell = wi * n + li
        samples = []
        for _ in range(bootstrap):
            weight = np.bincount(rng.integers(0, m, m), minlength=m)[g]
            Wb = np.bincount(cell, weights=weight, minlength=n * n).reshape(n, n)
            samples.append(bradley_terry(Wb, iters=500))
        lo, hi = np.percentile(np.stack(samples), [2.5, 97.5], axis=0)
        for i, b in enumerate(bots):
            out[b]["lo"], out[b]["hi"] = float(lo[i]), float(hi[i])
    return out


def matrix(records, bots: list[str]) -> dict:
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
