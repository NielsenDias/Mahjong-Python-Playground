"""Micro-benchmarks for hot functions. Run: pytest bench/ --benchmark-only

M1 adds benchmarks for the engine's own agari/shanten, legal-action masks and
state cloning, compared against the `mahjong` library baselines below.
"""

import pytest
from mahjong.agari import Agari
from mahjong.shanten import Shanten
from mahjong.tile import TilesConverter

from mahjong_playground import ROUND_END, GameState, mask_to_list, parse_tiles

HAND_14 = parse_tiles("123456789m123p11z")  # complete hand
HAND_14_FAR = parse_tiles("1479m258p369s1234z")  # far from tenpai


@pytest.fixture
def state():
    g = GameState(seed=0)
    g.new_round()
    return g


def test_new_round(benchmark):
    g = GameState(seed=0)
    benchmark(g.new_round)


def test_legal_actions(benchmark, state):
    benchmark(state.legal_actions, 0)


def test_mask_to_list(benchmark, state):
    benchmark(mask_to_list, state.legal_actions(0))


def test_clone(benchmark, state):
    benchmark(state.clone)


def test_to_34_array(benchmark):
    benchmark(TilesConverter.to_34_array, HAND_14)


@pytest.mark.parametrize("hand", [HAND_14, HAND_14_FAR], ids=["complete", "far"])
def test_lib_shanten(benchmark, hand):
    h34 = TilesConverter.to_34_array(hand)
    benchmark(Shanten().calculate_shanten, h34)


def test_lib_agari(benchmark):
    h34 = TilesConverter.to_34_array(HAND_14)
    benchmark(Agari().is_agari, h34)


def test_full_round_random(benchmark):
    import random

    g = GameState(seed=0)
    rng = random.Random(0)

    def run():
        g.new_round()
        while g.phase != ROUND_END:
            p = g.to_act()[0]
            g.step(p, rng.choice(mask_to_list(g.legal_actions(p))), False)

    benchmark(run)


# --- engine hand evaluation (#25, #26) vs library baselines above -------------
from mahjong_playground.hand import is_agari, shanten, suit_keys, waits  # noqa: E402


@pytest.mark.parametrize("hand", [HAND_14, HAND_14_FAR], ids=["complete", "far"])
def test_engine_shanten(benchmark, hand):
    c = TilesConverter.to_34_array(hand)
    benchmark(shanten, c, suit_keys(c))


def test_engine_agari(benchmark):
    c = TilesConverter.to_34_array(HAND_14)
    benchmark(is_agari, c, suit_keys(c))


def test_engine_waits(benchmark):
    c = TilesConverter.to_34_array(parse_tiles("123456789m123p1z"))
    benchmark(waits, c, suit_keys(c))
