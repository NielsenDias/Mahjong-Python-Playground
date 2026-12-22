"""Rule checks of the move review: danger against riichi and tile efficiency."""

from mahjong_playground.tiles import parse_tiles
from mahjong_playground.web.review_rules import danger, judge_discard


def _counts(text: str) -> list[int]:
    c = [0] * 34
    for t in parse_tiles(text):
        c[t >> 2] += 1
    return c


def _t(name: str) -> int:
    return parse_tiles(name)[0] >> 2


def _unseen(hand: list[int], *seen: str) -> list[int]:
    u = [4 - n for n in hand]
    for s in seen:
        for t in parse_tiles(s):
            u[t >> 2] -= 1
    return u


def _pond(text: str) -> int:
    b = 0
    for t in parse_tiles(text):
        b |= 1 << (t >> 2)
    return b


def _judge(hand: str, played: str, ponds=(), seen: str = ""):
    c = _counts(hand)
    return judge_discard(c, 4, True, _unseen(c, seen), list(ponds), _t(played),
                         [t for t in range(34) if c[t]])  # fmt: skip


# 2-shanten after cutting 5m, 1z or 7z; 1z is genbutsu against the riichi
FAR = "123m46p13s57s99s1z7z5m"


def test_danger_levels():
    pond = _pond("1z5m")
    u = [4] * 34
    assert danger(_t("5m"), [pond], u) == 0  # genbutsu
    assert danger(_t("2m"), [pond], u) == 4  # suji of 5m
    assert danger(_t("5p"), [pond], u) == 10  # live middle tile
    assert danger(_t("1s"), [pond], u) == 6  # live terminal
    assert danger(_t("6z"), [pond], u) == 3


def test_live_tile_into_riichi_from_far_is_a_blunder():
    j = _judge(FAR, "5m", ponds=[_pond("1z9m")], seen="1z9m")
    assert j["label"] == "blunder" and "riichi" in j["reason"]
    assert j["better"] == _t("1z")


def test_folding_with_genbutsu_is_not_marked():
    assert _judge(FAR, "1z", ponds=[_pond("1z9m")], seen="1z9m") is None


def test_pushing_from_tenpai_is_not_marked():
    hand = "123m456p789s1122z5p"  # tenpai after the 5p
    assert _judge(hand, "5p", ponds=[_pond("1z9m")], seen="9m") is None


def test_breaking_tenpai_is_a_blunder():
    hand = "123m456p789s11z23s5z"  # cut 5z: tenpai on 1s / 4s
    j = _judge(hand, "2s")
    assert j["label"] == "blunder" and "tenpai" in j["reason"]
    assert j["better"] == _t("5z")


def test_moving_away_from_tenpai_is_a_mistake():
    hand = "123m456p78s11z2z3z4z5z"  # 2-shanten cutting an honour, 3-shanten cutting 7s
    j = _judge(hand, "7s")
    assert j["label"] == "mistake" and "shanten" in j["reason"]


# 1-shanten after any of these; acceptance: 3z 29 tiles, 1m 17, 6s 9
WIDE = "12234m999p23467s3z"


def test_losing_acceptance_is_a_mistake():
    j = _judge(WIDE, "1m")
    assert j["label"] == "mistake" and "17" in j["reason"] and "29" in j["reason"]
    assert j["better"] == _t("3z")


def test_losing_most_of_the_acceptance_is_a_blunder():
    assert _judge(WIDE, "6s")["label"] == "blunder"


def test_best_efficiency_is_not_marked():
    assert _judge(WIDE, "3z") is None


def test_python_fallback_agrees(monkeypatch):
    from mahjong_playground.web import review_rules

    c = _counts(WIDE)
    opts = [t for t in range(34) if c[t]]
    native = review_rules.evaluate(c, 4, _unseen(c), True, opts)
    monkeypatch.setattr(review_rules, "_discard_eval", None)
    assert review_rules.evaluate(c, 4, _unseen(c), True, opts) == native
