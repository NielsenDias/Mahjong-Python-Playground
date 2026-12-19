"""Micro-benchmarks for hot functions. Run: pytest bench/ --benchmark-only

M1 adds benchmarks for the engine's own agari/shanten, legal-action masks and
state cloning, compared against the `mahjong` library baselines below.
"""

import pytest
from mahjong.agari import Agari
from mahjong.shanten import Shanten
from mahjong.tile import TilesConverter

from mahjong_playground import GameBoard, parse_tiles

HAND_14 = parse_tiles("123456789m123p11z")  # complete hand
HAND_14_FAR = parse_tiles("1479m258p369s1234z")  # far from tenpai


@pytest.fixture
def board():
    b = GameBoard(seed=0)
    b.setup_board()
    return b


def test_setup_board(benchmark):
    b = GameBoard(seed=0)
    benchmark(b.setup_board)


def test_check_actions(benchmark, board):
    benchmark(board.check_actions)


def test_to_34_array(benchmark):
    benchmark(TilesConverter.to_34_array, HAND_14)


@pytest.mark.parametrize("hand", [HAND_14, HAND_14_FAR], ids=["complete", "far"])
def test_lib_shanten(benchmark, hand):
    h34 = TilesConverter.to_34_array(hand)
    benchmark(Shanten().calculate_shanten, h34)


def test_lib_agari(benchmark):
    h34 = TilesConverter.to_34_array(HAND_14)
    benchmark(Agari().is_agari, h34)


def test_full_round_tsumogiri(benchmark):
    b = GameBoard(seed=0)

    def run():
        _, _, actions = b.setup_board()
        while actions:
            _, _, actions = b.update("discard")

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
