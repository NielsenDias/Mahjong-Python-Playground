import copy

import pytest

from mahjong_playground import GameBoard
from mahjong_playground.testing import make_wall
from mahjong_playground.tiles import NUM_TILES


def all_tiles(board: GameBoard) -> list[int]:
    tiles = board.wall[board.wall_pos :]
    for part in board.dead_wall.values():
        tiles += part
    for p in board.players:
        tiles += p["closed"] + p["open"] + p["discard"] + p["drawn"]
    return tiles


def snapshot(board: GameBoard):
    d = {k: v for k, v in vars(board).items() if k != "rng"}
    return copy.deepcopy(d)


@pytest.fixture
def board():
    b = GameBoard(seed=123)
    b.setup_board()
    return b


# --- setup -------------------------------------------------------------------


def test_setup_deals_correct_sizes(board):
    assert sum(len(v) for v in board.dead_wall.values()) == 14
    for i, p in enumerate(board.players):
        assert len(p["closed"]) == 13
        assert len(p["drawn"]) == (1 if i == 0 else 0)
    assert board.live_tiles_left == NUM_TILES - 14 - 52 - 1
    assert board.player_turn == 0
    assert "discard" in board.current_possible_actions


def test_setup_conserves_tiles(board):
    assert sorted(all_tiles(board)) == list(range(NUM_TILES))


def test_setup_with_forced_wall():
    wall = make_wall(hands=["123456789m1234p"], draws="5p", dead="1z")
    b = GameBoard()
    b.setup_board(wall=wall)
    assert b.dead_wall["dora_indicator"] == [108]
    assert b.players[0]["closed"] == sorted(wall[14:27])
    assert b.players[0]["drawn"] == [wall[66]]


def test_setup_rejects_bad_wall():
    with pytest.raises(ValueError):
        GameBoard().setup_board(wall=list(range(135)) + [0])


# --- seeding (#16) -----------------------------------------------------------


def test_same_seed_same_game():
    a, b = GameBoard(seed=7), GameBoard(seed=7)
    a.setup_board()
    b.setup_board()
    for _ in range(20):
        a.update("discard", [0])
        b.update("discard", [0])
    assert snapshot(a) == snapshot(b)


def test_different_seeds_differ():
    a, b = GameBoard(seed=1), GameBoard(seed=2)
    a.setup_board()
    b.setup_board()
    assert a.wall != b.wall


def test_setup_seed_argument_reseeds():
    a = GameBoard()
    a.setup_board(seed=5)
    b = GameBoard(seed=5)
    b.setup_board()
    assert a.wall == b.wall


# --- discard -----------------------------------------------------------------


def test_tsumogiri(board):
    drawn = board.players[0]["drawn"][0]
    ok, turn, actions = board.update("discard")
    assert ok and turn == 1
    assert board.players[0]["discard"] == [drawn]
    assert len(board.players[0]["closed"]) == 13
    assert len(board.players[1]["drawn"]) == 1
    assert "discard" in actions


def test_discard_from_hand_keeps_drawn(board):
    p = board.players[0]
    target, drawn = p["closed"][2], p["drawn"][0]
    ok, _, _ = board.update("discard", [2])
    assert ok
    assert p["discard"] == [target]
    assert drawn in p["closed"] and len(p["closed"]) == 13
    assert p["closed"] == sorted(p["closed"])


@pytest.mark.parametrize("bad", [[13], [-1], [True], ["0"], [0, 1]])
def test_invalid_discard_index_is_rejected_without_side_effects(board, bad):
    # #17: index == len(closed) used to pass the bounds check
    before = snapshot(board)
    ok, turn, _ = board.update("discard", bad)
    assert not ok and turn == 0
    assert snapshot(board) == before


def test_unknown_or_unavailable_action_rejected(board):
    before = snapshot(board)
    assert board.update("ron")[0] is False
    assert board.update("nonsense")[0] is False
    assert snapshot(board) == before


# --- check_actions purity (#19) ----------------------------------------------


def test_check_actions_does_not_mutate(board):
    before = snapshot(board)
    for _ in range(3):
        board.check_actions()
    assert snapshot(board) == before


# --- wall exhaustion (#18) ---------------------------------------------------


def test_wall_exhaustion_ends_round():
    b = GameBoard(seed=9)
    b.setup_board()
    discards = 0
    while not b.round_over:
        ok, _, _ = b.update("discard")
        assert ok
        discards += 1
    assert discards == 70  # East's initial draw + 69 live-wall draws
    assert b.result == "ryuukyoku"
    assert b.current_possible_actions == []
    assert b.update("discard")[0] is False
    assert sorted(all_tiles(b)) == list(range(NUM_TILES))


# --- riichi / tsumo detection ------------------------------------------------


def test_tsumo_detected():
    b = GameBoard()
    b.setup_board(wall=make_wall(hands=["123456789m123p1z"], draws="1z"))
    assert "tsumo" in b.current_possible_actions


def test_riichi_detected_when_tenpai_after_discard():
    b = GameBoard()
    b.setup_board(wall=make_wall(hands=["123456789m123p1z"], draws="9s"))
    actions = b.current_possible_actions
    assert "riichi" in actions and "tsumo" not in actions


@pytest.mark.slow
@pytest.mark.parametrize("seed", range(200))
def test_random_play_fuzz(seed):
    import random

    rng = random.Random(seed)
    b = GameBoard(seed=seed)
    b.setup_board()
    steps = 0
    while not b.round_over:
        idx = rng.randrange(14)
        ok, _, _ = b.update("discard", [] if idx == 13 else [idx])
        assert ok
        steps += 1
        assert steps <= 70
    assert sorted(all_tiles(b)) == list(range(NUM_TILES))
