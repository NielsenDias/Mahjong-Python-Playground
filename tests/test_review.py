"""Move review: screening with the network, paired playouts, labels."""

from pathlib import Path

import pytest

from mahjong_playground import native
from mahjong_playground.actions import PASS, RON, TSUMO
from mahjong_playground.agents import HeuristicAgent
from mahjong_playground.engine import CALL
from mahjong_playground.importers import import_mjlog
from mahjong_playground.runner import Table
from mahjong_playground.train.numpy_net import shared
from mahjong_playground.web import review

needs_core = pytest.mark.skipif(not native.available(), reason="needs the C++ core")
MJLOG = Path(__file__).parent / "data" / "mjlog"


def _bot_log(seed: int = 3):
    table = Table([HeuristicAgent() for _ in range(4)], seed=seed)
    while table.step():
        pass
    return table.log


def _decisions(gl, seat):
    """(index, mask, game before the action) for every decision of ``seat``."""
    g = gl.new_game()
    for i, x in enumerate(gl.actions):
        p, a = x >> 7, x & 127
        if p == seat:
            mask = g.legal_actions(p)
            if mask & (mask - 1):
                yield i, mask, g
        g.step(p, a)


def test_screen_skips_forced_and_matches_net():
    gl = _bot_log()
    got = review.screen(gl, 0, shared())
    want = [i for i, _m, _g in _decisions(gl, 0)]
    assert [d["index"] for d in got] == want
    for d in got:
        top = max(d["probs"], key=d["probs"].get)
        assert d["top"] == top
        unmarkable = d["action"] == d["top"] or d["probs"][d["action"]] >= review.ERROR_P
        # a move a rule check marked is not played out
        assert (d["job"] is None) == (unmarkable or d["rule"] is not None)
        if d["rule"] is not None:
            assert d["action"] != d["top"] and d["probs"][d["action"]] < review.VETO_P
        assert d["action"] in d["probs"]


def test_no_mark_before_the_move():
    gl = _bot_log()
    k = len(gl.actions) // 3
    assert all(d["index"] < k for d in review.screen(gl, 0, shared(), upto=k))


def test_labels_from_cost():
    lf = review.label_from
    assert lf(0.30, 0.05, 0.05, False) == "blunder"
    assert lf(0.15, 0.05, 0.05, False) == "mistake"
    assert lf(0.15, 0.10, 0.05, False) is None  # inside the noise
    assert lf(0.05, 0.01, 0.05, False) is None  # too small to mark
    # strong players make this move often (the network gives it >= 20 %): the playout
    # bots may just not know how to follow it up (e.g. a pon going for toitoi)
    assert lf(0.30, 0.05, 0.25, False) is None
    assert lf(0.12, 0.05, 0.05, True) == "brilliant"
    assert lf(0.12, 0.05, 0.20, True) is None  # the network saw it too
    assert lf(0.12, 0.08, 0.05, True) is None  # inside the noise


def test_screen_imported_mjlog():
    xml = (MJLOG / "2026122000gm-00a9-0000-40448f13.xml").read_text()
    gl = import_mjlog(xml).log
    got = review.screen(gl, 0, shared())
    assert got
    discards = [d for d in got if d["kind"] == "discard"]
    assert discards
    g = gl.new_game()
    by_index = {d["index"]: d for d in discards}
    for i, x in enumerate(gl.actions):
        p, a = x >> 7, x & 127
        g.step(p, a)
        d = by_index.get(i)
        if d and len(g.history) == d["round"]:
            assert g.state.discards[0][d["slot"]] & 63 == (a if a < 34 else (4, 13, 22)[a - 34])


def _find_decision(pred, seeds=range(40)):
    for seed in seeds:
        gl = _bot_log(seed)
        for i, mask, g in _decisions(gl, 0):
            if pred(g, mask, i, gl):
                return gl, i, mask
    raise AssertionError("not found")


@needs_core
def test_terminal_candidates_ron():
    gl, i, _mask = _find_decision(lambda g, m, i, gl: g.state.phase == CALL and m >> RON & 1)
    job = review.make_job(gl, 0, i, [PASS, RON], {PASS: 0.5, RON: 0.5}, n=32)
    out = review.review_job(job)
    for a in (PASS, RON):
        v = out["values"][a]
        assert 1 <= v["rank"] <= 4
    assert out["se"] >= 0


@needs_core
def test_game_ending_win_is_exact():
    def last_win(g, m, i, gl):
        return i == len(gl.actions) - 1 and (m >> TSUMO & 1 or m >> RON & 1)

    gl, i, mask = _find_decision(last_win, range(200))
    a = gl.actions[i] & 127
    job = review.make_job(gl, 0, i, [a], {a: 1.0}, n=16)
    out = review.review_job(job)
    assert out["values"][a]["se"] == 0
    assert out["values"][a]["rank"] in (1, 2, 3, 4)


@needs_core
def test_review_job_labels_a_discard():
    gl = _bot_log()
    d = next(d for d in review.screen(gl, 0, shared()) if d["job"])
    out = review.review_job(dict(d["job"], n=48))
    assert out["index"] == d["index"]
    assert out["label"] in (None, "mistake", "blunder", "brilliant")
    assert set(out["values"]) == set(d["job"]["candidates"])
    assert out["better"] is None or out["better"] in d["job"]["candidates"]


def test_scripted_game_values_the_candidate_not_the_log():
    """An imported game's next round is scripted; a candidate that ends the round must be
    valued from its own result, not from the log's next round."""
    xml = (MJLOG / "2026122000gm-00a9-0000-40448f13.xml").read_text()
    gl = import_mjlog(xml).log
    gl.rounds[1]["scores"] = [1, 2, 3, 4]  # the log's next round, poisoned
    g = gl.new_game()
    for i, x in enumerate(gl.actions):
        p, a = x >> 7, x & 127
        mask = g.legal_actions(p)
        if a in (TSUMO, RON) and mask & (mask - 1):
            after, ended = review._play_candidate(gl, p, i, a)[::2]
            assert ended
            assert after.scores != [1, 2, 3, 4]
            assert sum(after.scores) + 1000 * after.sticks == 100000
            return
        if g.step(p, a) is not None:
            break
    pytest.skip("first round has no win decision")


def test_website_screening_is_cached(monkeypatch):
    gl = _bot_log()
    calls = []
    real = review.screen
    monkeypatch.setattr(review, "screen", lambda *a, **k: calls.append(1) or real(*a, **k))
    a = review.review_jobs(gl, 0)
    b = review.review_jobs(gl, 0)
    assert len(calls) == 1 and a == b


def test_a_careless_player_gets_rule_marks():
    # seat 0 discards at random: the rule checks mark it often, with a reason, at once
    from mahjong_playground.agents import RandomAgent
    from mahjong_playground.config import DEFAULT_RULES
    from mahjong_playground.runner import play_game

    gl = play_game(
        [RandomAgent(seed=3), HeuristicAgent(), HeuristicAgent(), HeuristicAgent()],
        DEFAULT_RULES,
        5,
    )[1]
    got = review.screen(gl, 0, shared())
    marks = review.rule_marks(got)
    assert len(marks) >= 10
    assert all(m["reason"] and m["label"] in ("mistake", "blunder") for m in marks)
    assert any(m["label"] == "blunder" for m in marks)
    # the careful heuristic seats get far fewer
    calm = review.rule_marks(review.screen(gl, 1, shared()))
    assert len(calm) < len(marks) / 3
