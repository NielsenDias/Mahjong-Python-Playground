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


def test_toitoi_shanten():
    from mahjong_playground.arena.bots.tier3 import toitoi_shanten

    c = [0] * 34
    for t in (0, 9, 18, 27):
        c[t] = 3
    c[31] = 2
    assert toitoi_shanten(c, 4) == -1  # complete
    c[31] = 1
    assert toitoi_shanten(c, 4) == 0  # tanki wait
    c = [0] * 34
    for t in range(13):
        c[t] = 1
    assert toitoi_shanten(c, 4) == 4 * 2 + 1 - 1


def test_skips_victim_turn():
    from types import SimpleNamespace

    from mahjong_playground.arena.bots.tier4 import _skips

    # seat 3 discards, seat 2 calls: turn order 3 -> 0 -> 1 -> 2, so 0 and 1 are skipped
    o = SimpleNamespace(last_discarder=3, player=2)
    assert _skips(o, 0) and _skips(o, 1) and not _skips(o, 3)
    o = SimpleNamespace(last_discarder=1, player=2)  # the next player calls: nobody skipped
    assert not any(_skips(o, v) for v in range(4))
