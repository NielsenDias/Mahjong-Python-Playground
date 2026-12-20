"""Web GUI backend (#47): session logic and HTTP smoke test."""

import json
import threading
import urllib.error
import urllib.request

import pytest

from mahjong_playground.agents import HeuristicAgent
from mahjong_playground.runner import play_game
from mahjong_playground.web import server
from mahjong_playground.web.server import Session


def play_out(s: Session, limit: int = 20000) -> int:
    n = 0
    while not s.game.over and n < limit:
        n += 1
        if s.round_end:
            s.round_end = None
            continue
        if not s.step_bot():
            v = s.view()
            p = v["waiting"][0]
            s.act(p, v["legal"][str(p)][0]["action"])
    return n


def test_session_plays_full_game_with_human():
    s = Session()
    s.new({"seed": 3, "seats": ["human", "heuristic", "random", "rule:both:honors:0"]})
    play_out(s)
    v = s.view()
    json.dumps(v)
    assert v["over"] and v["final"]["scores"] == s.game.scores
    assert len(v["history"]) == len(s.game.history)


def test_session_round_end_pauses_and_hides_hands():
    s = Session()
    s.new({"seed": 1, "seats": ["heuristic"] * 4, "reveal": False})
    v = s.view()
    assert v["state"]["seats"][1]["hand"] is None  # hidden without reveal
    assert v["state"]["seats"][0]["hand"] is not None  # viewer (seat 0 in watch mode)
    assert "wall" not in v["state"]
    while not s.round_end:
        assert s.step_bot()
    assert not s.step_bot()  # paused until continue
    re = s.round_end
    assert all(seat["hand"] is not None for seat in re["state"]["seats"])
    assert re["result"]["deltas"] == list(s.game.history[-1][3].deltas)
    s.reveal = True
    assert "wall" in s.view()["state"]


def test_session_rejects_illegal_and_bot_seat_actions():
    s = Session()
    s.new({"seed": 0, "seats": ["human", "heuristic", "heuristic", "heuristic"]})
    with pytest.raises(ValueError):
        s.act(1, 0)  # not a human seat
    v = s.view()
    legal = {a["action"] for a in v["legal"]["0"]}
    bad = next(a for a in range(81) if a not in legal)
    with pytest.raises(ValueError):
        s.act(0, bad)


def test_session_scenario_and_replay():
    s = Session()
    s.new({"seed": 2, "seats": ["heuristic"] * 4,
           "scenario": {"hands": ["123456789m1234p"], "draws": "5p", "dora": "1z"}})  # fmt: skip
    st = s.game.state
    assert st.dora_indicators[0] >> 2 == 27
    _g, log = play_game([HeuristicAgent() for _ in range(4)], seed=5)
    s.load_replay(log.to_dict())
    s.seek(10**6)
    v = s.view()
    assert v["mode"] == "replay" and v["index"] == len(log.actions)
    s.seek(-5)
    assert s.view()["index"] == 0


def test_http_smoke():
    httpd = server.serve(port=0, open_browser=False)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        html = urllib.request.urlopen(base + "/").read().decode()
        assert "Mahjong playground" in html
        assert urllib.request.urlopen(base + "/tiles/Man1.svg").status == 200
        v = json.load(urllib.request.urlopen(base + "/api/state"))
        p = v["waiting"][0]
        a = v["legal"][str(p)][0]["action"]
        body = json.dumps({"seat": p, "action": a}).encode()
        req = urllib.request.Request(base + "/api/act", data=body)
        assert json.load(urllib.request.urlopen(req))["mode"] == "play"
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(base + "/../pyproject.toml")
        assert e.value.code == 404
        bad = urllib.request.Request(base + "/api/act", data=b'{"seat": 0, "action": 999}')
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(bad)
        assert e.value.code == 400
        log = json.load(urllib.request.urlopen(base + "/api/log"))
        assert log["actions"]
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_session_wall_stats_when_revealed():
    s = Session()
    s.new({"seed": 1, "seats": ["heuristic"] * 4, "reveal": True})
    ws = s.view()["wall_stats"]
    assert [r["seat"] for r in ws] == [0, 1, 2, 3]
    s.reveal = False
    assert "wall_stats" not in s.view()
