"""Win odds and wall favour as jobs that split over browser workers (#129).

The website has no threads: the page asks the game worker for the position
(``GET /api/odds_position``), sends one ``odds_job`` per odds worker, each with its share
of the playouts and its own seeds, and merges the answers with ``merge_odds`` (ported to
``site/web.js``). With one part the numbers equal the core's single-threaded ones.
"""

from __future__ import annotations

import math

from .. import odds
from ..log import rules_from_dict, rules_to_dict

LIVE_N = 192  # as Session.odds_view
WALL_N = 256
_FIELDS = ("win", "first", "deal_in", "avg_rank")


def position_json(pos: dict) -> dict:
    """An ``odds.position`` dict that survives JSON (rules as a dict)."""
    return dict(pos, rules=rules_to_dict(pos["rules"]))


def odds_job(job: dict) -> dict:
    """``{"pos": position_json, "part": i, "parts": k}`` -> this part's n-weighted sums."""
    pos = dict(job["pos"], rules=rules_from_dict(job["pos"]["rules"]))
    part, parts = int(job.get("part", 0)), max(1, int(job.get("parts", 1)))
    live = odds.compute(pos, n=math.ceil(LIVE_N / parts),
                        seed=len(pos["actions"]) * parts + part, threads=1)  # fmt: skip
    wall = odds.compute(dict(pos, actions=[]), n=math.ceil(WALL_N / parts), seed=part,
                        reshuffle=False, eps=0.1, full_game=False, threads=1)  # fmt: skip
    n = live["n"]
    sums = {k: [x * n for x in live[k]] for k in _FIELDS}
    sums["draw"] = live["draw"] * n
    return {"n": n, "sums": sums,
            "wall": {"n": wall["n"], "win": [x * wall["n"] for x in wall["win"]],
                     "draw": wall["draw"] * wall["n"]}}  # fmt: skip


def merge_odds(parts: list[dict]) -> dict:
    """Merge ``odds_job`` answers into the shape ``Session.odds_view`` returns."""
    n = sum(p["n"] for p in parts)
    wn = sum(p["wall"]["n"] for p in parts)
    out = {"available": True, "hidden": False, "n": n}
    for k in _FIELDS:
        out[k] = [sum(p["sums"][k][q] for p in parts) / n for q in range(4)]
    out["draw"] = sum(p["sums"]["draw"] for p in parts) / n
    out["wall"] = {"win": [sum(p["wall"]["win"][q] for p in parts) / wn for q in range(4)],
                   "draw": sum(p["wall"]["draw"] for p in parts) / wn, "n": wn}  # fmt: skip
    return out
