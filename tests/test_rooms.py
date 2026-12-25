"""Multiplayer rooms (#149): guest seats in the GUI session and the guest API."""

import json

import pytest

from mahjong_playground import odds
from mahjong_playground.web.api import dispatch
from mahjong_playground.web.server import Session


def call(s, path, body=None, method="POST", query=None):
    return dispatch(s, None, method, path, query or {}, body)


def room(seats=("human", "guest", "heuristic", "guest"), seed=5):
    s = Session()
    s.new({"seed": seed, "seats": list(seats)})
    return s


def drive(s, limit=20000):
    """Play to the end: bots step, every seated human (host or guest) takes its first
    choice, every human reads the round result."""
    for _ in range(limit):
        if s.game.over and not s.round_end:
            return
        if s.round_end:
            for p in s.humans():
                if s.kinds[p] == "guest":
                    assert call(s, "/api/guest/continue", {"seat": p})[0] == 200
            if s.round_end:
                assert call(s, "/api/continue", {})[0] == 200
            continue
        if s.step_bot():
            continue
        p = next(p for p in s.game.to_act() if p in s.humans())
        if s.kinds[p] == "guest":
            v = s.guest_view(p)
            assert v["waiting"] == [p]
            a = v["legal"][str(p)][0]["action"]
            assert call(s, "/api/guest/act", {"seat": p, "action": a})[0] == 200
        else:
            v = s.view()
            a = v["legal"][str(p)][0]["action"]
            s.act(p, a)
    raise AssertionError("game did not finish")


def test_empty_guest_seats_are_played_by_the_heuristic():
    s = room()
    assert s.humans() == [0]
    assert not s.shared()
    assert s.view()["names"][1] == "Open seat (bot playing)"
    drive(s)
    assert s.game.over


def test_full_game_with_two_guests():
    s = room()
    s.seat_guest(1, "Ana")
    s.seat_guest(3, "Bo")
    assert s.humans() == [0, 1, 3] and s.shared()
    drive(s)
    v = s.guest_view(1)
    json.dumps(v)
    assert v["over"] and v["final"]["scores"] == s.game.scores


def test_guest_sees_only_their_own_hand_and_is_you():
    s = room()
    s.seat_guest(1, "Ana")
    v = s.guest_view(1)
    assert v["guest"] and v["viewer"] == 1
    assert v["kinds"][1] == "human" and v["kinds"][0] == "guest"
    assert v["names"][0] == "Host" and v["names"][1] == "Ana"
    hands = [seat["hand"] for seat in v["state"]["seats"]]
    assert hands[1] is not None and all(h is None for p, h in enumerate(hands) if p != 1)
    assert "seed" not in v
    assert "wall" not in v["state"]


def test_host_cannot_act_for_a_guest_and_guest_not_for_others():
    s = room(seats=("guest", "human", "heuristic", "heuristic"))
    s.seat_guest(0, "Ana")
    assert s.view()["waiting"] == []  # the dealer's first move is the guest's, not ours
    a = s.guest_view(0)["legal"]["0"][0]["action"]
    with pytest.raises(ValueError):
        s.act(0, a)  # /api/act is the host's own seats only
    status, _ = call(s, "/api/act", {"seat": 0, "action": a})
    assert status == 400
    status, _ = call(s, "/api/guest/act", {"seat": 1, "action": a})  # the host's seat
    assert status == 400
    status, _ = call(s, "/api/guest/act", {"seat": 2, "action": a})  # a bot seat
    assert status == 400
    assert call(s, "/api/guest/act", {"seat": 0, "action": a})[0] == 200


def test_guest_routes_need_an_occupied_seat():
    s = room()
    assert call(s, "/api/guest/state", {"seat": 1})[0] == 400
    assert call(s, "/api/guest/state", {"seat": 7})[0] == 400
    assert call(s, "/api/guest/nope", {"seat": 1})[0] == 400
    assert call(s, "/api/room/seat", {"seat": 2, "name": "X"})[0] == 400  # not a guest seat
    assert call(s, "/api/room/seat", {"seat": 1, "name": "Ana"})[0] == 200
    status, v = call(s, "/api/guest/state", {"seat": 1})
    assert status == 200 and v["viewer"] == 1


def test_odds_and_wall_favour_hidden_at_a_shared_table():
    s = room()
    assert "wall_stats" in s.view()  # alone: always shown
    s.seat_guest(1, "Ana")
    assert "wall_stats" not in s.view() and "wall_stats" not in s.guest_view(1)
    assert s.odds_position() is None and s.odds_position(1) is None
    assert call(s, "/api/odds_position", method="GET", query={"viewer": ["1"]})[1] == {
        "available": False
    }
    s.odds_all = True
    assert "wall_stats" in s.view() and "wall_stats" in s.guest_view(1)
    s.odds_all = False
    s.reveal = True
    assert "wall_stats" in s.guest_view(1)
    assert all(seat["hand"] is not None for seat in s.guest_view(1)["state"]["seats"])
    s.reveal = False
    s.bench(1, True)  # handed to a bot: the host is alone again
    assert "wall_stats" in s.view()
    if odds.available():
        assert s.odds_position() is not None


def test_spectating_host_sees_everything():
    s = room(seats=("guest", "guest", "heuristic", "heuristic"))
    s.seat_guest(0, "Ana")
    s.seat_guest(1, "Bo")
    assert s.odds_visible(None) and not s.odds_visible(0)
    assert "wall_stats" in s.view() and "wall_stats" not in s.guest_view(0)


def test_bot_reasoning_hidden_from_shared_table():
    s = room(seats=("human", "guest", "heuristic", "heuristic"))
    s.seat_guest(1, "Ana")
    for _ in range(200):
        if any(x and x.get("info") for x in s.last):
            break
        if s.round_end:
            s.continue_round(None)
        elif not s.step_bot():
            p = next(p for p in s.game.to_act() if p in s.humans())
            if s.kinds[p] == "guest":
                s.guest_act(p, s.guest_view(p)["legal"][str(p)][0]["action"])
            else:
                s.act(p, s.view()["legal"][str(p)][0]["action"])
    assert any(x and x.get("info") for x in s.last)
    for v in (s.view(), s.guest_view(1)):
        assert not any(x and "info" in x for x in v["last"])


def test_next_round_waits_for_every_seated_human():
    s = room()
    s.seat_guest(1, "Ana")
    s.seat_guest(3, "Bo")
    while not s.round_end:
        if not s.step_bot():
            p = next(p for p in s.game.to_act() if p in s.humans())
            if s.kinds[p] == "guest":
                s.guest_act(p, s.guest_view(p)["legal"][str(p)][0]["action"])
            else:
                s.act(p, s.view()["legal"][str(p)][0]["action"])
    assert s.view()["continue_waiting"] == [0, 1, 3]
    call(s, "/api/guest/continue", {"seat": 1})
    assert s.round_end and s.guest_view(3)["continue_waiting"] == [0, 3]
    call(s, "/api/continue", {})
    assert s.round_end
    s.bench(3, True)  # the host hands the idle guest to a bot: nobody left to wait for
    assert s.round_end is None


def test_bench_and_give_back():
    s = room()
    s.seat_guest(1, "Ana")
    s.bench(1, True)
    assert 1 not in s.humans() and s.view()["names"][1] == "Ana (bot playing)"
    assert call(s, "/api/guest/act", {"seat": 1, "action": 0})[0] == 400
    s.bench(1, False)
    assert 1 in s.humans()
    s.seat_guest(1, None)
    assert 1 not in s.humans() and s.view()["room"]["guests"] == {}


def test_new_game_keeps_guests_in_guest_seats():
    s = room()
    s.seat_guest(1, "Ana")
    s.seat_guest(3, "Bo")
    s.new({"seed": 1, "seats": ["human", "guest", "heuristic", "heuristic"]})
    assert s.guests == {1: "Ana"}
    assert s.view()["room"]["guests"] == {"1": "Ana"}


def test_guest_log_only_once_the_game_is_over():
    s = room()
    s.seat_guest(1, "Ana")
    assert call(s, "/api/guest/log", {"seat": 1})[0] == 400
    drive(s)
    status, log = call(s, "/api/guest/log", {"seat": 1})
    assert status == 200 and log["seed"] == 5
    assert call(s, "/api/guest/log", {"seat": 1, "format": "x"})[0] == 400


def test_single_player_unchanged():
    s = Session()
    v = s.view()
    assert "room" not in v and "wall_stats" in v and v["waiting"] in ([], [0])
    assert v["others_waiting"] == [] and v["continue_waiting"] == []
