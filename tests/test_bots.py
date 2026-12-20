"""Every registered Elo World bot plays legal, deterministic games."""

import pytest

from mahjong_playground.arena import BOTS, pair_jobs, play_job
from mahjong_playground.arena.bots.tier1 import ALPHABETICAL, TILE_NAMES
from mahjong_playground.config import RuleConfig

FAST = RuleConfig(game_length="tonpuusen")


@pytest.mark.parametrize("name", sorted(BOTS))
def test_bot_plays_legal_games(name):
    # Table raises on an illegal action; vs heuristic and vs itself
    for seats in ((name, "heuristic", name, "heuristic"), (name,) * 4):
        a = play_job((seats, 1), FAST)
        assert a == play_job((seats, 1), FAST)  # deterministic per seed
        assert sorted(a["ranking"]) == [0, 1, 2, 3]


def test_alphabetical_order():
    assert TILE_NAMES[ALPHABETICAL[0]] == "east wind"
    assert TILE_NAMES[ALPHABETICAL[-1]] == "white dragon"


def test_never_win_never_wins():
    for job in pair_jobs(["never-win", "random"], range(3)):
        rec = play_job(job, FAST)
        for p, s in enumerate(rec["seats"]):
            if s == "never-win":
                assert rec["stats"][p]["wins"] == 0
