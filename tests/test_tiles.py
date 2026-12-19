import pytest

from mahjong_playground.tiles import parse_tiles, tile_type, tiles_to_string


def test_parse_basic_ids():
    assert parse_tiles("1m") == [0]
    assert parse_tiles("9m1p") == [32, 36]
    assert parse_tiles("1z7z") == [108, 132]


def test_parse_takes_distinct_copies():
    assert parse_tiles("1111m") == [0, 1, 2, 3]


def test_red_fives():
    assert parse_tiles("0m0p0s") == [16, 52, 88]
    assert parse_tiles("5555m") == [17, 18, 19, 16]  # non-red copies first
    assert parse_tiles("05m") == [16, 17]
    with pytest.raises(ValueError):
        parse_tiles("00m")
    assert tiles_to_string([16, 17], aka=True) == "05m"
    assert tiles_to_string([16, 17]) == "55m"


def test_parse_shared_pool():
    used: set[int] = set()
    assert parse_tiles("11m", used) == [0, 1]
    assert parse_tiles("11m", used) == [2, 3]
    with pytest.raises(ValueError):
        parse_tiles("1m", used)


@pytest.mark.parametrize("bad", ["11111m", "8z", "0z", "12", "1x"])
def test_parse_rejects_invalid(bad):
    with pytest.raises(ValueError):
        parse_tiles(bad)


def test_roundtrip():
    s = "123m456p789s1234567z"
    assert tiles_to_string(parse_tiles(s)) == s


def test_tile_type():
    assert [tile_type(t) for t in (0, 3, 4, 135)] == [0, 0, 1, 33]
