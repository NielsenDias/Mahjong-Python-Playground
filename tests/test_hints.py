"""Discard hints for the GUI (#119, #121): every discard's shanten, the tiles that improve
it (or the waits once tenpai) and how many of them are unseen, from public info only."""

from mahjong_playground.web.hints import discard_hints
from mahjong_playground.web.server import Session


def _scenario(hand, draws, dora="9m"):
    s = Session()
    s.new({"seed": 1, "seats": ["human", "heuristic", "heuristic", "heuristic"],
           "scenario": {"hands": [hand, "", "", ""], "draws": draws, "dora": dora}})  # fmt: skip
    return s


def test_tenpai_discard_lists_waits_and_tiles_left():
    s = _scenario("123m456p789s1122z", "3z")
    hints = {h["tile"]: h for h in discard_hints(s.game.state, 0)}
    assert {t for t, h in hints.items() if h["shanten"] == 0} == {29}  # only 3z stays tenpai
    h = hints[29]
    assert [w["tile"] for w in h["waits"]] == [27, 28]  # shanpon on 1z / 2z
    assert [w["left"] for w in h["waits"]] == [2, 2]
    assert h["left"] == 4 and h["furiten"] is False


def test_dora_indicator_counts_as_seen():
    s = _scenario("123m456p789s1122z", "3z", dora="1z")
    h = discard_hints(s.game.state, 0)[0]
    assert h["tile"] == 29
    assert [w["left"] for w in h["waits"]] == [1, 2]


def test_furiten_when_a_wait_is_in_own_pond():
    s = _scenario("123m456p789s1122z", "3z")
    st = s.game.state
    h = discard_hints(st, 0)[0]
    st.discards[0].append(27)  # pretend we threw 1z earlier
    h2 = discard_hints(st, 0)[0]
    assert h["furiten"] is False and h2["furiten"] is True


def test_hints_ignore_hidden_information():
    s = _scenario("123m456p789s1122z", "3z")
    st = s.game.state
    before = discard_hints(st, 0)
    other = st.clone()
    for p in (1, 2, 3):  # scramble the other hands: hints must not change
        other.counts[p] = [0] * 34
        other.counts[p][27] = 2
        other.counts[p][28] = 2
    assert discard_hints(other, 0) == before


def test_view_carries_hints_for_the_human_only_on_their_discard():
    s = _scenario("123m456p789s1122z", "3z")
    v = s.view()
    assert v["waiting"] == [0]
    assert v["hints"]["0"][0]["tile"] == 29
    s.act(0, 29)  # cut 3z: now the bots are to act, no hints
    assert s.view()["hints"] == {}


def test_every_discard_type_gets_a_hint_sorted_best_first():
    s = _scenario("1239m456p78s1135z", "7z", dora="9p")
    hints = discard_hints(s.game.state, 0)
    assert sorted(h["tile"] for h in hints) == [0, 1, 2, 8, 12, 13, 14, 24, 25, 27, 29, 31, 33]
    keys = [(h["shanten"], -h["left"]) for h in hints]
    assert keys == sorted(keys)
    assert hints[0]["shanten"] == 2 and hints[0]["tile"] in (8, 29, 31, 33)  # an isolated tile


def test_before_tenpai_the_waits_are_the_tiles_that_improve_the_hand():
    s = _scenario("1239m456p78s1135z", "7z", dora="9p")
    h = {h["tile"]: h for h in discard_hints(s.game.state, 0)}[33]  # cut the 7z
    assert h["shanten"] == 2 and h["furiten"] is False
    improving = {w["tile"] for w in h["waits"]}
    assert {23, 26, 8, 29, 31} <= improving  # 6s/9s finish 78s; 9m, 3z, 5z make pairs
    assert 18 not in improving and 19 not in improving  # 1s and 2s join nothing
    assert h["left"] == sum(w["left"] for w in h["waits"])
