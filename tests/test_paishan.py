"""Mahjong Soul wall strings to the engine layout (#132)."""

import pytest

from mahjong_playground.importers.paishan import parse_wall_text, to_paishan
from mahjong_playground.tiles import parse_tiles
from mahjong_playground.wall_analysis import wall_for_seed


def _types(wall):
    return [t >> 2 for t in wall]


def _split(s):
    return [s[i : i + 2] for i in range(0, len(s), 2)]


def test_round_trip_every_dealer():
    for dealer in range(4):
        wall = wall_for_seed(dealer)
        got, aka = parse_wall_text(to_paishan(wall, dealer), "majsoul", dealer)
        assert _types(got) == _types(wall) and aka
        assert sorted(got) == list(range(136))


def test_deal_order_is_4_4_4_1_from_the_dealer():
    s = to_paishan(wall_for_seed(3), dealer=1)
    wall, _ = parse_wall_text(s, "majsoul", dealer=1)
    tiles = _split(s)
    dealer_hand = parse_tiles("".join(tiles[0:4] + tiles[16:20] + tiles[32:36] + tiles[48:49]))
    assert sorted(_types(wall[13:26])) == sorted(_types(dealer_hand))
    next_hand = parse_tiles("".join(tiles[4:8] + tiles[20:24] + tiles[36:40] + tiles[49:50]))
    assert sorted(_types(wall[26:39])) == sorted(_types(next_hand))
    assert _types(wall[52:122]) == _types(parse_tiles("".join(tiles[52:122])))


def test_dead_wall_positions():
    s = to_paishan(wall_for_seed(5), 0)
    dead = _split(s)[122:]
    wall, _ = parse_wall_text(s, "majsoul", 0)
    # checked on a real record (tests/test_majsoul.py): indicators at 131, 129, ...,
    # each ura just before its indicator, the first kan replacement the last tile
    assert wall[126] >> 2 == parse_tiles(dead[9])[0] >> 2  # first dora indicator
    assert wall[127] >> 2 == parse_tiles(dead[8])[0] >> 2  # first ura indicator
    assert wall[128] >> 2 == parse_tiles(dead[7])[0] >> 2  # second dora indicator
    assert wall[122] >> 2 == parse_tiles(dead[13])[0] >> 2  # first rinshan
    assert [wall[i] >> 2 for i in (123, 124, 125)] == [parse_tiles(dead[k])[0] >> 2
                                                       for k in (12, 11, 10)]  # fmt: skip


def test_engine_order_is_taken_as_is():
    wall = wall_for_seed(1)
    text = "".join(f"{(t >> 2) % 9 + 1}{'mpsz'[(t >> 2) // 9]}" for t in wall)
    got, aka = parse_wall_text(text, "engine")
    assert _types(got) == _types(wall) and not aka


@pytest.mark.parametrize(
    "bad", ["", "1m" * 4, "1m2m3m4m5m6m7m8m9m" * 15, "0z" + "1m" * 135, "1x" * 136]
)
def test_rejects_non_walls(bad):
    with pytest.raises(ValueError):
        parse_wall_text(bad)


def test_rejects_unknown_order():
    with pytest.raises(ValueError):
        parse_wall_text(to_paishan(wall_for_seed(0)), "tenhou")
