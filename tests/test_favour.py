"""Wall favour for full and partly known walls, fair-deal test (#132)."""

import random

import pytest

from mahjong_playground import odds
from mahjong_playground.config import DEFAULT_RULES
from mahjong_playground.favour import (
    fair_deal_test,
    fill_unknown,
    round_favour,
    start_shanten_null,
)
from mahjong_playground.wall_analysis import wall_for_seed

native = pytest.mark.skipif(not odds.available(), reason="needs the C++ core")


def _setup(seed, dealer=0):
    return dict(wall=wall_for_seed(seed), dealer=dealer, round_wind=0, scores=[25000] * 4,
                honba=0, sticks=0)  # fmt: skip


@native
def test_full_wall_matches_the_play_tab_numbers():
    setup = _setup(7)
    got = round_favour(setup, DEFAULT_RULES)
    pos = {"rules": DEFAULT_RULES, **setup, "actions": []}
    want = odds.compute(pos, n=256, reshuffle=False, eps=0.1, full_game=False, threads=4)
    assert got["known"] == 136 and got["favour"]["win"] == want["win"]
    assert len(got["seats"]) == 4 and got["seats"][0]["seat"] == 0


def test_fill_keeps_known_tiles_and_is_a_permutation():
    wall = wall_for_seed(1)
    known = [i < 60 for i in range(136)]
    out = fill_unknown(wall, known, random.Random(0))
    assert out[:60] == wall[:60] and sorted(out) == list(range(136)) and out != wall


@native
def test_partial_wall_mostly_unknown():
    known = [i < 56 or i == 126 for i in range(136)]
    got = round_favour(_setup(2, dealer=1), DEFAULT_RULES, known)
    assert got["known"] == 57 and got["favour"]["n"] == 32 * 8
    assert abs(sum(got["favour"]["win"]) + got["favour"]["draw"] - 1) < 0.05


def test_without_core_favour_is_none(monkeypatch):
    monkeypatch.setattr(odds, "available", lambda: False)
    got = round_favour(_setup(3), DEFAULT_RULES)
    assert got["favour"] is None and len(got["seats"]) == 4


def test_fair_deal_test_flags_dealt_tenpai_every_time():
    assert fair_deal_test([0] * 12)["p_better"] < 0.001
    r = fair_deal_test(start_shanten_null(200, seed=99)[:40])
    assert r["p_better"] > 0.01 and r["p_worse"] > 0.01
    assert r["rounds"] == 40 and 2 < r["fair_mean"] < 4


def test_fair_deal_never_says_impossible():
    r = fair_deal_test([0])
    assert 0 < r["p_better"] < 0.05
    assert fair_deal_test([6])["p_worse"] > 0


@native
def test_round_favour_single_thread_needs_no_pool(monkeypatch):
    # Pyodide (the website, #129) can't start threads: threads=1 must not use a pool
    from mahjong_playground import favour

    setup = _setup(5)
    known = [i < 70 for i in range(136)]
    want = round_favour(setup, DEFAULT_RULES, known, seed=3, threads=4)

    def boom(*a, **k):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(favour, "ThreadPoolExecutor", boom)
    got = round_favour(setup, DEFAULT_RULES, known, seed=3, threads=1)
    assert got == want
