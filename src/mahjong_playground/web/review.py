"""Move review: mark clearly bad moves and unexpectedly strong ones (#129).

Design: ``docs/superpowers/specs/2026-12-22-move-review-design.md``.

1. :func:`screen` runs the behaviour-cloning network (numpy) on every decision of one seat
   (a decision = more than one legal action). Where the seat played the network's top
   move nothing more happens: no mark.
2. Every other decision becomes a job. :func:`review_job` plays out the seat's move and
   the network's top 2 from the seat's point of view (``odds.compute(viewer=seat)``: the
   other hands and the wall are redealt, riichi hands stay tenpai), with the same seed
   for every candidate so the playouts are paired, and compares expected final placement.
3. :func:`label_from` marks the move only when the difference is clear of the noise:
   ``blunder``, ``mistake`` or ``brilliant``; everything else stays unmarked.

Jobs are plain JSON (the website runs them in its odds workers).
"""

from __future__ import annotations

import hashlib
import json
import math

from ..actions import (
    DISCARD_AKA,
    FIVES,
    KYUUSHU,
    NUM_ACTIONS,
    PASS,
    RIICHI,
    RON,
    TSUMO,
    action_name,
)
from ..encode import Encoder
from ..log import GameLog, pack, rules_to_dict

MISTAKE = 0.10  # expected places lost
BLUNDER = 0.25
BRILLIANT_P = 0.10  # the network gave the move less than this
NOISE_Z = 2.0  # a mark needs the difference beyond NOISE_Z paired standard errors
N_APP = 512  # playouts per candidate
N_WEB = 192
CALLS = (38, 39, 40, 41, 42)  # chi low / mid / high, pon, daiminkan


def game_key(gl: GameLog) -> str:
    """Identifies the game (not how far it has been played)."""
    d = gl.to_dict()
    ident = {k: d.get(k) for k in ("seed", "rules", "first_wall", "rounds", "source")}
    return hashlib.sha1(json.dumps(ident, sort_keys=True).encode()).hexdigest()[:16]


def _kind(a: int) -> str:
    if a < DISCARD_AKA + 3:
        return "discard"
    if a == RIICHI:
        return "riichi"
    if a in CALLS or 43 <= a < 77:
        return "call"
    if a in (TSUMO, RON):
        return "win"
    if a == PASS:
        return "pass"
    return "other"  # kyuushu


def _discard_type(a: int) -> int:
    return a if a < 34 else FIVES[a - DISCARD_AKA]


def screen(gl: GameLog, seat: int, net, upto: int | None = None, n: int = N_APP) -> list[dict]:
    """Every decision of ``seat`` in ``gl.actions[:upto]`` with the network's view of it.

    ``slot``: the pond index of the discard (riichi: of the riichi tile) or the meld index
    of a call, so the GUI can put a mark on the right tile. ``job``: the playouts to run
    (``None`` when the seat played the network's top move)."""
    enc = Encoder(oracle=False)
    acts = gl.actions if upto is None else gl.actions[:upto]
    log_d = None
    out = []
    g = gl.new_game()
    for i, x in enumerate(acts):
        p, a = x >> 7, x & 127
        st = g.state
        if p == seat:
            mask = g.legal_actions(p)
            if mask & (mask - 1):
                pr = net.probs(enc.encode(st, p), mask)
                top = int(pr.argmax())
                ranked = sorted((b for b in range(NUM_ACTIONS) if mask >> b & 1),
                                key=lambda b: -pr[b])  # fmt: skip
                probs = {b: round(float(pr[b]), 4) for b in [*ranked[:3], a]}
                kind = _kind(a)
                slot = len(st.melds[p]) if kind == "call" else len(st.discards[p])
                job = None
                if a != top:
                    if log_d is None:
                        log_d = gl.to_dict()
                    cands = list(dict.fromkeys([a, *ranked[:2]]))
                    job = _job(log_d, gl, seat, i, cands, probs, n)
                out.append({"index": i, "round": len(g.history), "action": a, "kind": kind,
                            "slot": slot, "probs": probs, "top": top, "job": job})  # fmt: skip
        g.step(p, a)
    return out


def _job(log_d: dict, gl: GameLog, seat: int, index: int, cands, probs, n: int) -> dict:
    return {"key": game_key(gl), "log": log_d, "seat": seat, "index": index,
            "candidates": [int(c) for c in cands],
            "probs": {int(k): float(v) for k, v in probs.items()}, "n": n,
            "seed": index}  # fmt: skip


def make_job(gl: GameLog, seat: int, index: int, cands, probs, n: int = N_APP) -> dict:
    """A job by hand (tests, tools): ``cands`` played out at decision ``index``."""
    return _job(gl.to_dict(), gl, seat, index, cands, probs, n)


def _value(gl: GameLog, seat: int, index: int, cand: int, n: int, seed: int,
           threads: int) -> dict:  # fmt: skip
    """``{"ranks": [...], "win", "deal_in"}`` of ``seat`` after playing ``cand``."""
    from .. import native, odds

    g = gl.new_game()
    start = 0
    for i, x in enumerate(gl.actions[:index]):
        if g.step(x >> 7, x & 127) is not None:
            start = i + 1
    before = odds.position(g, gl.actions[start:index])
    n_hist = len(g.history)
    g.step(seat, cand)
    if g.over:  # the game ends here: the placement is known
        rank = g.ranking.index(seat) + 1
        return {"ranks": [rank] * n, "win": None, "deal_in": None}
    if len(g.history) == n_hist:  # the round goes on
        pos = dict(before, actions=[*before["actions"], pack(seat, cand)])
        r = odds.compute(pos, n=n, seed=seed, viewer=seat, want_ranks=True, threads=threads)
        return {"ranks": r["ranks"], "win": r["win"][seat], "deal_in": r["deal_in"][seat]}
    # the round ended: play on from the next round, nothing about it known yet
    pos = odds.position(g, [])
    pos["wall"] = list(native._require().shuffle_wall(seed))
    r = odds.compute(pos, n=n, seed=seed, viewer=4, ranks_of=seat, threads=threads)
    return {"ranks": r["ranks"], "win": None, "deal_in": None}


def _paired(a: list[int], b: list[int]) -> tuple[float, float]:
    """Mean and standard error of ``a - b`` playout by playout."""
    d = [x - y for x, y in zip(a, b, strict=True)]
    k = len(d)
    mean = sum(d) / k
    var = sum((x - mean) ** 2 for x in d) / (k - 1) if k > 1 else 0.0
    return mean, math.sqrt(var / k)


def label_from(cost: float, se: float, your_p: float, best_is_yours: bool) -> str | None:
    """The mark for a decision. ``best_is_yours``: ``cost`` is how many places your move
    gains over the network's top move; otherwise how many it loses to the best one."""
    if cost <= NOISE_Z * se:
        return None
    if best_is_yours:
        return "brilliant" if your_p < BRILLIANT_P else None
    if cost > BLUNDER:
        return "blunder"
    if cost >= MISTAKE:
        return "mistake"
    return None


def review_job(job: dict, threads: int = 1) -> dict:
    """Play out a job's candidates and label the decision."""
    gl = GameLog.from_dict(job["log"])
    seat, index = int(job["seat"]), int(job["index"])
    n, seed = int(job["n"]), int(job["seed"])
    cands = [int(c) for c in job["candidates"]]
    probs = {int(k): float(v) for k, v in job["probs"].items()}
    vals = {c: _value(gl, seat, index, c, n, seed, threads) for c in cands}
    mean = {c: sum(v["ranks"]) / n for c, v in vals.items()}
    yours = cands[0]
    best = min(cands, key=lambda c: (mean[c], c != yours))
    if best == yours:
        top = max((c for c in cands if c != yours), key=lambda c: probs.get(c, 0), default=None)
        cost, se = _paired(vals[top]["ranks"], vals[yours]["ranks"]) if top is not None else (0, 0)
        label = label_from(cost, se, probs.get(yours, 0.0), True)
        better = None
    else:
        cost, se = _paired(vals[yours]["ranks"], vals[best]["ranks"])
        label = label_from(cost, se, probs.get(yours, 0.0), False)
        better = best
    values = {}
    for c, v in vals.items():
        _m, s = _paired(v["ranks"], [0] * n)
        values[c] = {"rank": mean[c], "se": s, "win": v["win"], "deal_in": v["deal_in"],
                     "name": action_name(c), "p": probs.get(c)}  # fmt: skip
    return {"key": job.get("key"), "seat": seat, "index": index, "action": yours,
            "label": label, "cost": round(cost, 4), "se": round(se, 4), "better": better,
            "values": values}  # fmt: skip


def mark(decision: dict, result: dict) -> dict:
    """What the GUI shows for a labelled decision."""
    better = result["better"]
    return {"index": decision["index"], "round": decision["round"], "kind": decision["kind"],
            "slot": decision["slot"], "label": result["label"], "action": decision["action"],
            "name": action_name(decision["action"]), "better": better,
            "better_name": action_name(better) if better is not None else None,
            "cost": result["cost"], "values": result["values"]}  # fmt: skip


__all__ = ["KYUUSHU", "game_key", "label_from", "make_job", "mark", "review_job", "screen",
           "rules_to_dict"]  # fmt: skip
