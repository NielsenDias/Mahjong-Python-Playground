"""Viewer-mode playouts (move review): hidden tiles redrawn from one seat's point of view."""

from collections import Counter

import pytest

from mahjong_playground import native, odds
from mahjong_playground.agents import HeuristicAgent
from mahjong_playground.engine import CALL
from mahjong_playground.hand import shanten, waits
from mahjong_playground.log import pack
from mahjong_playground.runner import Table

pytestmark = pytest.mark.skipif(not native.available(), reason="needs the C++ core")


def _find(pred, max_seeds: int = 60):
    """(game, round_actions) at the first decision of seat 0 where ``pred(state)`` holds."""
    for seed in range(max_seeds):
        table = Table([HeuristicAgent() for _ in range(4)], seed=seed)
        start = 0
        while not table.game.over:
            g = table.game
            n_hist = len(g.history)
            mask = g.legal_actions(0) if 0 in g.to_act() else 0
            if mask & (mask - 1) and pred(g.state):
                return g, list(table.log.actions[start:])
            table.step()
            if len(g.history) != n_hist:
                start = len(table.log.actions)
    raise AssertionError("no such position")


def _riichi_opponent(st):
    return any(st.riichi[q] for q in (1, 2, 3))


def _open_meld(st):
    return any(st.melds[q] for q in (1, 2, 3))


def _sample(pos, viewer, seed):
    core = native._require()
    return core.redraw_sample(native.make_rules(pos["rules"]), pos["wall"], pos["round_wind"],
                              pos["dealer"], pos["scores"], pos["honba"], pos["sticks"],
                              pos["actions"], viewer, seed)  # fmt: skip


def _unseen_wall(st):
    pos = list(range(st.live_pos, st.live_end))
    pos += list(range(122 + st.kans, 126))
    pos += [126 + 2 * i for i in range(st.num_dora, 5)] + [127 + 2 * i for i in range(5)]
    return pos


def test_viewer_hand_and_melds_kept():
    g, acts = _find(_open_meld)
    pos = odds.position(g, acts)
    st = g.state
    for seed in range(20):
        got = _sample(pos, 0, seed)
        assert got["counts"][0] == list(st.counts[0])
        assert [len(m) for m in got["melds"]] == [len(m) for m in st.melds]
        assert [sum(c) for c in got["counts"]] == [sum(c) for c in st.counts]


def test_hidden_tiles_conserved():
    g, acts = _find(_open_meld)
    pos = odds.position(g, acts)
    st = g.state
    unseen = _unseen_wall(st)

    def hidden(counts, wall):
        c = Counter()
        for q in (1, 2, 3):
            for t, k in enumerate(counts[q]):
                c[t] += k
        for i in unseen:
            c[wall[i] >> 2] += 1
        return c

    before = hidden(st.counts, st.wall)
    for seed in range(20):
        got = _sample(pos, 0, seed)
        assert hidden(got["counts"], got["wall"]) == before
    assert len({tuple(map(tuple, _sample(pos, 0, s)["counts"])) for s in range(5)}) > 1


def _check_riichi(pos, st):
    for seed in range(50):
        got = _sample(pos, 0, seed)
        for q in (1, 2, 3):
            if not st.riichi[q]:
                continue
            c = got["counts"][q]
            if sum(c) % 3 == 2:  # holding a drawn tile: tenpai without it is not checked here
                continue
            need = 4 - len(st.melds[q])
            assert shanten(c, melds_needed=need) == 0, (seed, q, c)
            for t in waits(c, closed=not st.melds[q]):
                assert not st.discarded_types[q] >> t & 1, (seed, q, t)


def test_riichi_opponent_stays_tenpai_not_furiten():
    g, acts = _find(_riichi_opponent)
    _check_riichi(odds.position(g, acts), g.state)


def test_sampler_terminates_late():
    g, acts = _find(lambda st: _riichi_opponent(st) and st.live_end - st.live_pos <= 12, 200)
    _check_riichi(odds.position(g, acts), g.state)


def test_default_mode_unchanged():
    g, acts = _find(_open_meld)
    pos = odds.position(g, acts)
    a = odds.compute(pos, n=64, seed=3, threads=2)
    assert odds.compute(pos, n=64, seed=3, threads=2, viewer=-1) == a
    assert "ranks" not in a
    # computed with the core on main before the viewer mode existed
    assert a["win"] == [0.109375, 0.640625, 0.171875, 0.03125]
    assert a["avg_rank"] == [2.734375, 2.453125, 2.375, 2.4375]
    assert a["delta"] == [-1096.875, 532.8125, 1312.5, -795.3125]


def test_paired_ranks():
    g, acts = _find(_open_meld)
    pos = odds.position(g, acts)
    r1 = odds.compute(pos, n=40, seed=7, threads=2, viewer=0, want_ranks=True)
    r2 = odds.compute(pos, n=40, seed=7, threads=3, viewer=0, want_ranks=True)
    assert len(r1["ranks"]) == 40 and set(r1["ranks"]) <= {1, 2, 3, 4}
    assert r1["ranks"] == r2["ranks"]  # per-playout seeds: thread count does not matter
    assert abs(sum(r1["ranks"]) / 40 - r1["avg_rank"][0]) < 1e-9
    # two candidate discards of the viewer share the same redraw of the hidden tiles
    # (two discards after which the game is in the same phase with the same tiles left)
    mask = g.legal_actions(0)

    def after(x):
        st = g.state.clone()
        st.step(0, x)
        return st.phase, st.live_pos, [sum(c) for c in st.counts]

    found = 0
    by_shape: dict = {}
    for x in (x for x in range(34) if mask >> x & 1):
        by_shape.setdefault(repr(after(x)), []).append(x)
    for shape, xs in by_shape.items():
        # in a call window the redealt hands are asked again whether they can call that
        # tile, so different discards rightly diverge there
        if len(xs) < 2 or shape.startswith(f"({CALL},"):
            continue
        a, b = xs[:2]
        sa = _sample(dict(pos, actions=pos["actions"] + [pack(0, a)]), 0, 11)
        sb = _sample(dict(pos, actions=pos["actions"] + [pack(0, b)]), 0, 11)
        assert sa["counts"][1:] == sb["counts"][1:]
        assert sa["wall"] == sb["wall"]
        found += 1
    assert found


# --- call windows in viewer mode (final review of the move review) ----------------------

_SETUP = """
from mahjong_playground.game import Game
from mahjong_playground.config import RuleConfig
from mahjong_playground.testing import make_wall
from mahjong_playground.actions import PON, PASS, SELF_KAN
from mahjong_playground.engine import CALL
from mahjong_playground import odds
acts = []
def st(g, p, a):
    assert g.legal_actions(p) >> a & 1, (p, a)
    g.step(p, a)
    acts.append(p << 7 | a)
"""


def _isolated(code: str) -> None:
    """Run ``code`` in a fresh interpreter: a crash in the core must fail the test, not
    kill pytest."""
    import subprocess
    import sys

    r = subprocess.run([sys.executable, "-c", _SETUP + code], capture_output=True, text=True,
                       timeout=300)  # fmt: skip
    assert r.returncode == 0, (r.returncode, r.stderr[-2000:])


def test_robbing_a_kan_uses_the_redealt_hands():
    # seat 1 adds the 4th 5m to its pon; seat 2 really waits on 5m (chankan only)
    _isolated("""
w = make_wall(hands=["3m5m22p9p11s9s34567z", "55m147p258s369s22z", "46m123p678p789s11z"],
              draws="7z4z4z4z5m", seed=3)
g = Game(RuleConfig(), seed=0, first_wall=w)
def passall():
    while g.state.phase == CALL:
        st(g, g.to_act()[0], PASS)
st(g, 0, 4); st(g, 1, PON); st(g, 1, 28); passall()
st(g, 2, 30); passall(); st(g, 3, 30); passall(); st(g, 0, 33); passall()
pos = odds.position(g, acts)
pos["actions"] = pos["actions"] + [1 << 7 | (SELF_KAN + 4)]
for threads in (1, 4):
    r = odds.compute(pos, n=64, seed=1, viewer=1, want_ranks=True, threads=threads)
    assert len(r["ranks"]) == 64
""")


def test_answers_given_before_the_judged_seat_are_redone():
    # seat 0 discards 5m, seat 1 answers pon, seat 2 (judged) passes, seat 3 still pending
    _isolated("""
w = make_wall(hands=["5m1z1z2z2z3z3z4z4z5z5z6z6z", "55m147p258s369s77z",
                     "46m123p456p789p99s", "46m123s456s789s99p"], draws="7z", seed=3)
g = Game(RuleConfig(), seed=0, first_wall=w)
st(g, 0, 4); st(g, 1, PON); st(g, 2, PASS)
pos = odds.position(g, acts)
for threads in (1, 4):
    r = odds.compute(pos, n=256, seed=1, viewer=2, want_ranks=True, threads=threads)
    assert len(r["ranks"]) == 256
""")


def test_a_window_nobody_is_left_to_answer_still_closes():
    # the last answer is another seat's; after the redraw maybe no hidden seat can call
    _isolated("""
w = make_wall(hands=["5m1z1z2z2z3z3z4z4z5z5z6z6z", "55m147p258s369s77z",
                     "46m123p456p789p99s", "46m123s456s789s99p"], draws="7z", seed=3)
g = Game(RuleConfig(), seed=0, first_wall=w)
st(g, 0, 4); st(g, 1, PON); st(g, 2, PASS)
pos = odds.position(g, acts)
for viewer in (0, 4):
    for threads in (1, 4):
        r = odds.compute(pos, n=256, seed=1, viewer=viewer, threads=threads)
        assert abs(sum(r["avg_rank"]) - 10) < 1e-9
""")


def test_riichi_being_declared_counts_as_riichi():
    for seed in range(300):
        table = Table([HeuristicAgent() for _ in range(4)], seed=seed)
        start = 0
        while not table.game.over:
            g = table.game
            st = g.state
            if st.phase == CALL and st.riichi_declaring and st.last_discarder != 0:
                q = st.last_discarder
                pos = odds.position(g, list(table.log.actions[start:]))
                for s in range(30):
                    c = _sample(pos, 0, s)["counts"][q]
                    assert shanten(c, melds_needed=4 - len(st.melds[q])) == 0, (seed, s)
                    for t in waits(c, closed=not st.melds[q]):
                        assert not st.discarded_types[q] >> t & 1
                return
            n_hist = len(g.history)
            table.step()
            if len(g.history) != n_hist:
                start = len(table.log.actions)
    raise AssertionError("no riichi call window found")
