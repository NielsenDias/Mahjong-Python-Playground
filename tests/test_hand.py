"""Agari / shanten / waits, checked on known hands and differentially vs `mahjong` lib."""

import random

import pytest
from mahjong.shanten import Shanten

from mahjong_playground.hand import (
    is_agari,
    shanten,
    shanten_chiitoitsu,
    shanten_kokushi,
    suit_keys,
    waits,
)
from mahjong_playground.tiles import parse_tiles

YAO = [0, 8, 9, 17, 18, 26, 27, 28, 29, 30, 31, 32, 33]


def counts(s: str) -> list[int]:
    c = [0] * 34
    for t in parse_tiles(s):
        c[t >> 2] += 1
    return c


def types(s: str) -> list[int]:
    return sorted({t >> 2 for t in parse_tiles(s)})


@pytest.mark.parametrize(
    "hand,expected",
    [
        ("123456789m123p11z", -1),
        ("1133557799m1133p", -1),  # chiitoitsu
        ("19m19p19s12345677z", -1),  # kokushi
        ("123456789m123p1z", 0),
        ("1479m258p369s1234z", 6),
        ("1112345678999m1z", 0),  # chuuren tenpai + stray honor
    ],
)
def test_known_shanten(hand, expected):
    assert shanten(counts(hand)) == expected


def test_open_hand_shanten():
    # 1 open meld -> 10 closed tiles; 123m 456m + 11z 22z is a shanpon wait
    assert shanten(counts("123456m1122z"), melds_needed=3) == 0
    # 4 open melds -> tanki
    assert shanten(counts("11z"), melds_needed=0) == -1
    assert shanten(counts("1z"), melds_needed=0) == 0


def test_agari_known():
    assert is_agari(counts("123456789m123p11z"), suit_keys(counts("123456789m123p11z")))
    c = counts("1133557799m1133p")
    assert is_agari(c, suit_keys(c))
    assert not is_agari(c, suit_keys(c), closed=False)
    c = counts("19m19p19s12345677z")
    assert is_agari(c, suit_keys(c))
    c = counts("123456789m123p12z")
    assert not is_agari(c, suit_keys(c))


def test_chiitoitsu_requires_distinct_pairs():
    c = counts("11112233445566m")  # 1111m can't count as two chiitoitsu pairs
    assert is_agari(c, suit_keys(c)) == (Shanten().calculate_shanten(c) == -1)
    assert shanten_chiitoitsu(c) == 1


def test_kokushi_shanten():
    assert shanten_kokushi(counts("19m19p19s1234567z")) == 0  # 13-sided
    assert shanten_kokushi(counts("19m19p19s1234566z")) == 0  # waits on 7z
    assert shanten_kokushi(counts("19m19p19s1234556z")) == 0  # 12 kinds + pair
    assert shanten_kokushi(counts("19m19p19s1234555z")) == 1


@pytest.mark.parametrize(
    "hand,expected",
    [
        ("1112345678999m", "123456789m"),  # chuuren: 9-sided
        ("123456789m123p1z", "1z"),
        ("23m456789p123s11z", "14m"),
        ("1133557799m113p", "3p"),  # chiitoitsu tanki
        ("19m19p19s1234567z", "19m19p19s1234567z"),  # kokushi 13-sided
        ("19m19p19s1234566z", "7z"),
        ("1111m234p567s789s", ""),  # karaten: only 1m completes it, all 4 are held
    ],
)
def test_waits(hand, expected):
    c = counts(hand)
    lib = Shanten()
    brute = []
    for t in range(34):
        if c[t] < 4:
            c[t] += 1
            if lib.calculate_shanten(c) == -1:
                brute.append(t)
            c[t] -= 1
    assert waits(c) == brute
    assert waits(c) == types(expected)


def _near_complete(rng: random.Random, open_melds: int) -> list[int]:
    while True:
        c = [0] * 34
        for _ in range(4 - open_melds):
            if rng.random() < 0.6:
                s, i = rng.randrange(3), rng.randrange(7)
                for d in range(3):
                    c[s * 9 + i + d] += 1
            else:
                c[rng.randrange(34)] += 3
        c[rng.randrange(34)] += 2
        if max(c) <= 4:
            break
    for _ in range(rng.choice([0, 1, 1, 2, 3])):
        t = rng.choice([x for x in range(34) if c[x]])
        c[t] -= 1
        u = rng.choice([x for x in range(34) if c[x] < 4])
        c[u] += 1
    return c


def _special(rng: random.Random) -> list[int]:
    c = [0] * 34
    if rng.random() < 0.5:
        for t in rng.sample(range(34), 7):
            c[t] = 2
    else:
        for t in YAO:
            c[t] = 1
        c[rng.choice(YAO)] += 1
    t = rng.choice([x for x in range(34) if c[x]])
    c[t] -= 1
    c[rng.choice([x for x in range(34) if c[x] < 4])] += 1
    return c


def _check(c, open_melds, lib):
    closed = open_melds == 0
    k = suit_keys(c)
    ref = lib.calculate_shanten(c, use_chiitoitsu=closed, use_kokushi=closed)
    assert shanten(c, k, 4 - open_melds) == ref, c
    assert is_agari(c, k, closed) == (ref == -1), c
    t = next(x for x in range(34) if c[x])
    c[t] -= 1
    k = suit_keys(c)
    exp = []
    for u in range(34):
        if c[u] < 4:
            c[u] += 1
            if lib.calculate_shanten(c, use_chiitoitsu=closed, use_kokushi=closed) == -1:
                exp.append(u)
            c[u] -= 1
    assert waits(c, k, closed) == exp, c


def _run_differential(seed: int, n: int):
    rng = random.Random(seed)
    lib = Shanten()
    for _ in range(n):
        m = rng.randrange(5)
        if m == 0 and rng.random() < 0.2:
            c = _special(rng)
        elif rng.random() < 0.2:
            c = [0] * 34
            for t in rng.sample(range(136), 14 - 3 * m):
                c[t >> 2] += 1
        else:
            c = _near_complete(rng, m)
        _check(c, m, lib)


def test_differential_vs_lib_small():
    _run_differential(seed=0, n=1500)


@pytest.mark.slow
@pytest.mark.parametrize("seed", range(10))
def test_differential_vs_lib(seed):
    _run_differential(seed=1000 + seed, n=5000)
