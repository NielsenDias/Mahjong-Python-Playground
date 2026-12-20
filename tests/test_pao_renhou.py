"""Pao (liability) and renhou (#74), checked on both engines.

Seat 1 holds 55z 66z 77z 11m 99s + 1p 4p 9p. It pons haku from seat 0, hatsu from seat 2
and chun from seat 3 (seat 3 becomes liable), then waits on 1m / 9s.
"""

import pytest

from mahjong_playground import GameState, RuleConfig
from mahjong_playground.actions import PASS, PON, RON, TSUMO
from mahjong_playground.testing import make_wall

HANDS = ["5z9s", "556677z11m99s149p", "6z", "7z"]
DRAWS = "8p2p3p4p6p7p8s1m"
CALLS = [(0, 31), (1, PON), (1, 9), (2, 32), (1, PON), (1, 12), (2, 11), (3, 33), (1, PON),
         (1, 17), (2, 14), (3, 15)]  # fmt: skip
RON_9S = [*CALLS, (0, 26), (1, RON)]
TSUMO_1M = [*CALLS, (0, 25), (1, TSUMO)]


def engines():
    out = [GameState]
    try:
        from mahjong_playground.native import _core, make_rules
    except ImportError:  # pragma: no cover
        return out
    if _core is not None:
        out.append(lambda rules, seed=0: _NativeState(_core.GameState(make_rules(rules), seed)))
    return out


class _NativeState:
    def __init__(self, st):
        self.st = st

    def __getattr__(self, name):
        return getattr(self.st, name)


def play(make, rules, hands, draws, script, honba=0, sticks=0):
    st = make(rules)
    st.new_round(make_wall(hands, draws=draws, seed=1), 0, 0, [25000] * 4, honba, sticks)
    for p, a in script:
        while not (p in st.to_act() and st.legal_actions(p) >> a & 1):
            st.step(st.to_act()[0], PASS)
        st.step(p, a)
    r = st.result
    return tuple(r.deltas if hasattr(r, "deltas") else r["deltas"]), st


@pytest.mark.parametrize("make", engines())
def test_pao_daisangen(make):
    rules = RuleConfig()
    deltas, st = play(make, rules, HANDS, DRAWS, RON_9S)
    assert list(st.pao) == [-1, 3, -1, -1]
    assert deltas == (-16000, 32000, 0, -16000)  # discarder and liable seat split
    assert play(make, rules, HANDS, DRAWS, TSUMO_1M)[0] == (0, 32000, 0, -32000)
    # honba: the discarder pays them on ron, the liable seat on tsumo
    assert play(make, rules, HANDS, DRAWS, RON_9S, honba=2)[0] == (-16600, 32600, 0, -16000)
    assert play(make, rules, HANDS, DRAWS, TSUMO_1M, honba=2)[0] == (0, 32600, 0, -32600)
    off = RuleConfig(pao=False)
    assert play(make, off, HANDS, DRAWS, RON_9S)[0] == (-32000, 32000, 0, 0)
    assert play(make, off, HANDS, DRAWS, TSUMO_1M)[0] == (-16000, 32000, -8000, -8000)


@pytest.mark.parametrize("make", engines())
def test_pao_liable_seat_deals_in(make):
    # seat 3 (liable) discards the winning 9s itself: it pays everything
    hands = ["5z", "556677z11m99s149p", "6z", "7z9s"]
    script = [*CALLS[:-1], (3, 26), (1, RON)]
    assert play(make, RuleConfig(), hands, DRAWS, script)[0] == (0, 32000, 0, -32000)


@pytest.mark.parametrize("make", engines())
def test_renhou(make):
    # seat 1: 123m 456p 789s 234s + 1z, no yaku; the dealer's first discard is 1z
    hands = ["1z", "123m456p789s234s1z"]
    script = [(0, 27), (1, RON)]
    st = make(RuleConfig())
    st.new_round(make_wall(hands, draws="9m", seed=2), 0, 0, [25000] * 4, 0, 0)
    st.step(0, 27)
    assert not st.legal_actions(1) >> RON & 1  # off (Tenhou): no yaku, no ron
    assert play(make, RuleConfig(renhou="mangan"), hands, "9m", script)[0] == (
        -8000, 8000, 0, 0)  # fmt: skip
    assert play(make, RuleConfig(renhou="yakuman"), hands, "9m", script)[0] == (
        -32000, 32000, 0, 0)  # fmt: skip


def test_rule_validation():
    with pytest.raises(ValueError):
        RuleConfig(renhou="sometimes")
