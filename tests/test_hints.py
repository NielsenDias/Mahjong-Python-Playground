"""Discard hints for the GUI (#119): waits and unseen counts from public info only."""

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
    assert set(hints) == {29}  # only cutting 3z keeps the hand tenpai
    h = hints[29]
    assert [w["tile"] for w in h["waits"]] == [27, 28]  # shanpon on 1z / 2z
    assert [w["left"] for w in h["waits"]] == [2, 2]
    assert h["left"] == 4 and h["furiten"] is False


def test_dora_indicator_counts_as_seen():
    s = _scenario("123m456p789s1122z", "3z", dora="1z")
    (h,) = discard_hints(s.game.state, 0)
    assert [w["left"] for w in h["waits"]] == [1, 2]


def test_furiten_when_a_wait_is_in_own_pond():
    s = _scenario("123m456p789s1122z", "3z")
    st = s.game.state
    (h,) = discard_hints(st, 0)
    st.discards[0].append(27)  # pretend we threw 1z earlier
    (h2,) = discard_hints(st, 0)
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
    assert [h["tile"] for h in v["hints"]["0"]] == [29]
    s.act(0, 29)  # cut 3z: now the bots are to act, no hints
    assert s.view()["hints"] == {}
