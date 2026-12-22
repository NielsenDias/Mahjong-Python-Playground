"""Move review: mark clearly bad moves and unexpectedly strong ones (#129).

Design: ``docs/superpowers/specs/2026-12-22-move-review-design.md``.

1. :func:`screen` runs the behaviour-cloning network (numpy) on every decision of one seat
   (a decision = more than one legal action). Where the seat played the network's top
   move nothing more happens: no mark.
2. Every other decision becomes a job. :func:`review_job` plays out the seat's move and
   the network's top 2 from the seat's point of view (``odds.compute(viewer=seat)``: the
   other hands and the wall are redealt, riichi hands stay tenpai), with the same seed
   for every candidate so the playouts are paired, and compares expected final placement.
3. :func:`label_from` marks the move only when the difference is clear of the noise
   and the network also found the move unlikely (< 20 % for an error, < 10 % for a
   brilliant move): ``blunder``, ``mistake`` or ``brilliant``; everything else stays
   unmarked. Only unexpected moves get a mark.
4. Before any playout, :mod:`.review_rules` checks discards against textbook rules
   (a live tile against riichi with a genbutsu in hand, breaking tenpai, throwing most of
   the acceptance). Such a move is marked at once, with the reason, unless the network
   rates it well (``VETO_P``); it is not played out. Placement playouts rarely see one
   discard's cost, so these marks catch the clear errors they miss.

Jobs are plain JSON (the website runs them in its odds workers).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import sys
import threading
import time
from array import array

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
from .review_rules import VETO_EFFICIENCY_P, VETO_P, judge_state

MISTAKE = 0.10  # expected places lost
BLUNDER = 0.25
BRILLIANT_P = 0.10  # the network gave the move less than this
ERROR_P = 0.20  # mistakes / blunders too: a move strong players often make is not marked,
# since the playout bots may just not know how to follow it up (a pon for toitoi)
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
    (``None`` when no mark is possible: the network's top move, or one it gives
    ``ERROR_P`` or more)."""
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
                d = {"index": i, "round": len(g.history), "action": a, "kind": kind,
                     "slot": slot, "probs": probs, "top": top, "job": None,
                     "rule": None}  # fmt: skip
                rule = judge_state(st, p, a, mask) if a != top and probs[a] < VETO_P else None
                if rule is not None and rule["kind"] == "efficiency" \
                        and probs[a] >= VETO_EFFICIENCY_P:  # fmt: skip
                    rule = None
                if rule is not None:  # a textbook error: marked now, nothing to play out
                    d["rule"] = rule_mark(d, rule)
                elif a != top and probs[a] < ERROR_P:  # anything else can get no mark
                    if log_d is None:
                        log_d = gl.to_dict()
                    cands = list(dict.fromkeys([a, *ranked[:2]]))
                    job = _job(log_d, gl, seat, i, cands, probs, n)
                    job["decision"] = {k: d[k] for k in ("index", "round", "kind", "slot",
                                                         "action")}  # fmt: skip
                    d["job"] = job
                out.append(d)
        g.step(p, a)
    return out


def rule_mark(decision: dict, rule: dict) -> dict:
    """What the GUI shows for a decision a rule check marked (``review_rules``)."""
    better = rule["better"]
    return {"index": decision["index"], "round": decision["round"], "kind": decision["kind"],
            "slot": decision["slot"], "label": rule["label"], "action": decision["action"],
            "name": action_name(decision["action"]), "better": better,
            "better_name": action_name(better), "cost": None, "values": {},
            "reason": rule["reason"]}  # fmt: skip


def rule_marks(decisions: list[dict]) -> list[dict]:
    return [d["rule"] for d in decisions if d.get("rule")]


def _job(log_d: dict, gl: GameLog, seat: int, index: int, cands, probs, n: int) -> dict:
    key = game_key(gl)
    prefix = hashlib.sha1(array("q", gl.actions[: index + 1]).tobytes()).hexdigest()[:10]
    return {"id": f"{key}:{seat}:{index}:{prefix}", "key": key, "log": log_d, "seat": seat,
            "index": index,
            "candidates": [int(c) for c in cands],
            "probs": {int(k): float(v) for k, v in probs.items()}, "n": n,
            "seed": index}  # fmt: skip


def make_job(gl: GameLog, seat: int, index: int, cands, probs, n: int = N_APP) -> dict:
    """A job by hand (tests, tools): ``cands`` played out at decision ``index``."""
    return _job(gl.to_dict(), gl, seat, index, cands, probs, n)


def _play_candidate(gl: GameLog, seat: int, index: int, cand: int):
    """``(game after cand, position before it, round ended)``. An imported game's later
    rounds are scripted from the log; they are dropped first, so a candidate that ends the
    round moves on from its own result, by the rules."""
    from .. import odds

    g = gl.new_game()
    start = 0
    for i, x in enumerate(gl.actions[:index]):
        if g.step(x >> 7, x & 127) is not None:
            start = i + 1
    before = odds.position(g, gl.actions[start:index])
    g.rounds = None
    n_hist = len(g.history)
    g.step(seat, cand)
    return g, before, len(g.history) != n_hist


def _value(gl: GameLog, seat: int, index: int, cand: int, n: int, seed: int,
           threads: int) -> dict:  # fmt: skip
    """``{"ranks": [...], "win", "deal_in"}`` of ``seat`` after playing ``cand``."""
    from .. import native, odds

    g, before, ended = _play_candidate(gl, seat, index, cand)
    if g.over:  # the game ends here: the placement is known
        rank = g.ranking.index(seat) + 1
        return {"ranks": [rank] * n, "win": None, "deal_in": None}
    if not ended:  # the round goes on (the core holds cand back until it has redealt)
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
    if your_p >= ERROR_P:
        return None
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


def review_task(job: dict, threads: int = 1) -> dict:
    """A job run end to end: ``{"id", "mark"}``, the mark ``None`` for unmarked moves."""
    r = review_job(job, threads)
    return {"id": job["id"], "mark": mark(job["decision"], r) if r["label"] else None}


_JOBS_CACHE: list = [None, None]  # (key, answer) of the last review_jobs call


def review_jobs(gl: GameLog, seat: int, upto: int | None = None, n: int = N_WEB) -> dict:
    """The website's half: the jobs only; its odds workers run them (``review_task``).
    The last answer is kept: the page asks every 1.5 s and screening a whole game takes
    the game worker ~0.25 s."""
    from ..train.numpy_net import review_net

    key = (game_key(gl), seat, len(gl.actions) if upto is None else upto, n)
    if _JOBS_CACHE[0] != key:
        decisions = screen(gl, seat, review_net(web=sys.platform == "emscripten"), upto, n)
        jobs = [d["job"] for d in decisions if d["job"]]
        _JOBS_CACHE[:] = [key, {"key": key[0], "seat": seat, "total": len(jobs),
                                "jobs": jobs, "marks": rule_marks(decisions)}]  # fmt: skip
    return _JOBS_CACHE[1]


class Reviewer:
    """The app's half: one background thread works through the jobs of the game and seat
    asked for last; results are cached by job id (game, seat, decision, moves so far)."""

    def __init__(self, n: int = N_APP, threads: int | None = None) -> None:
        self.n = n
        self.threads = threads or max(1, (os.cpu_count() or 2) // 2)
        self.lock = threading.Condition()
        self.results: dict[str, dict | None] = {}
        self.queue: list[dict] = []
        self.current: tuple[str, int] | None = None
        self.running: dict | None = None
        self._thread: threading.Thread | None = None
        self._screened: tuple | None = None

    def _screen(self, gl: GameLog, seat: int, upto: int | None) -> list[dict]:
        from ..train.numpy_net import shared

        k = (game_key(gl), seat, len(gl.actions) if upto is None else upto, self.n)
        if self._screened is None or self._screened[0] != k:
            self._screened = (k, screen(gl, seat, shared(), upto, self.n))
        return self._screened[1]

    def request(self, gl: GameLog, seat: int, upto: int | None = None) -> dict:
        key = game_key(gl)
        decisions = self._screen(gl, seat, upto)
        jobs = [d["job"] for d in decisions if d["job"]]
        with self.lock:
            if self.current != (key, seat):
                self.queue = []
                self.current = (key, seat)
            queued = {j["id"] for j in self.queue}
            if self.running:
                queued.add(self.running["id"])
            self.queue += [j for j in jobs if j["id"] not in self.results and j["id"] not in queued]
            done = sum(j["id"] in self.results for j in jobs)
            marks = [self.results[j["id"]] for j in jobs if self.results.get(j["id"])]
            marks = sorted(marks + rule_marks(decisions), key=lambda m: m["index"])
            busy = bool(self.queue) or (self.running is not None
                                        and self.running["key"] == key)  # fmt: skip
            if self.queue and self._thread is None:
                self._thread = threading.Thread(target=self._work, daemon=True)
                self._thread.start()
            self.lock.notify_all()
        return {"key": key, "seat": seat, "done": done, "total": len(jobs), "marks": marks,
                "running": busy}  # fmt: skip

    def _work(self) -> None:
        while True:
            with self.lock:
                while not self.queue:
                    self.lock.wait()
                job = self.running = self.queue.pop(0)
            try:
                got = review_task(job, self.threads)["mark"]
            except Exception:  # a position the core refuses: leave the move unmarked
                got = None
            with self.lock:
                self.results[job["id"]] = got
                if len(self.results) > 5000:
                    for k in list(self.results)[:1000]:
                        del self.results[k]
                self.running = None
                self.lock.notify_all()

    def queued(self) -> list[dict]:
        with self.lock:
            return list(self.queue)

    def wait(self, timeout: float) -> bool:
        """Until the queue is empty (tests). Returns False on timeout."""
        end = time.monotonic() + timeout
        with self.lock:
            while self.queue or self.running:
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self.lock.wait(left)
        return True


__all__ = ["KYUUSHU", "game_key", "label_from", "make_job", "mark", "review_job", "rule_mark",
           "rule_marks", "screen", "rules_to_dict"]  # fmt: skip
