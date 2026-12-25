"""Web GUI backend (#47): session logic and HTTP smoke test."""

import json
import threading
import urllib.error
import urllib.parse
import urllib.request

import pytest

from mahjong_playground import odds
from mahjong_playground.agents import HeuristicAgent
from mahjong_playground.runner import play_game
from mahjong_playground.web import server
from mahjong_playground.web.api import dispatch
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
        # scripts and styles revalidate, so an open tab picks up a GUI update on reload (#121)
        assert urllib.request.urlopen(base + "/app.js").headers["Cache-Control"] == "no-cache"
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


def test_session_wall_stats_and_odds_at_all_times():
    s = Session()
    s.new({"seed": 1, "seats": ["human"] + ["heuristic"] * 3, "reveal": False})
    v = s.view()
    assert [r["seat"] for r in v["wall_stats"]] == [0, 1, 2, 3]
    assert v["state"].get("wall") is None  # the tiles themselves stay hidden
    if odds.available():
        pos, visible = s.odds_position()
        assert visible and not s.odds_view(pos, visible)["hidden"]


# --- seats: every bot and network (#83) ------------------------------------------------

from mahjong_playground.arena import BOTS  # noqa: E402
from mahjong_playground.web import seats  # noqa: E402


@pytest.fixture
def no_packaged_nets(monkeypatch, tmp_path):
    """The seat catalog without the packaged ``net:`` networks (``train/nets``)."""
    from mahjong_playground.train import numpy_net

    monkeypatch.setattr(numpy_net, "NETS_DIR", tmp_path / "no-nets")


def test_catalog_has_every_registry_bot():
    cat = seats.seat_catalog([], {})
    names = {e["name"] for e in cat}
    assert set(BOTS) <= names
    for e in cat:
        assert e["label"] and e["group"] and e["desc"]
    groups = {e["group"] for e in cat}
    assert {"Tier 1", "Tier 2", "Tier 3", "Tier 4"} <= groups


def test_catalog_ordered_by_skill_with_bands(tmp_path):
    ck = tmp_path / "best.pt"
    ck.write_bytes(b"x")
    net = f"ckpt:{ck}"
    ratings = {"heuristic": 1760, "random": 1150, net: 1800, "tanyao-only": 1600}
    cat = seats.seat_catalog([], ratings)
    names = [e["name"] for e in cat]
    assert names[:4] == [net, "heuristic", "tanyao-only", "random"]
    by = {e["name"]: e for e in cat}
    assert by[net]["elo"] == 1800 and by[net]["band"] == "Strongest (1750+)"
    assert by["tanyao-only"]["band"] == "Middling (1500–1649)"
    assert by["random"]["band"] == "Weak (below 1500)"
    assert by["coward"]["elo"] is None and by["coward"]["band"] == "Unrated"
    unrated = [e["name"] for e in cat if e["elo"] is None]
    assert unrated == sorted(unrated) and names[-len(unrated) :] == unrated
    assert by["heuristic"]["group"] == "Tier 2"  # Results tab still groups by tier


def test_results_store_ratings(tmp_path):
    from mahjong_playground.web.results import ResultsStore

    assert ResultsStore(str(tmp_path / "missing")).ratings() == {}


def test_network_labels():
    assert seats.network_label("mortal:/x/mortal_582500.pth") == "Mortal v4 (582k)"
    assert seats.network_label("mortal:/x/mortal3.pth") == "Mortal v3"
    assert seats.network_label("mortal:/x/other.pth") == "Mortal (other)"
    assert seats.network_label("ckpt:runs/bc1/best.pt") == "Network bc1/best.pt"
    assert seats.network_label("ckpt:runs/bc1/best.pt?rules=defense+riichi") == \
        "Network bc1/best.pt + defense, riichi"  # fmt: skip


def test_networks_deduplicated_and_described(tmp_path, no_packaged_nets):
    ck = tmp_path / "run" / "best.pt"
    ck.parent.mkdir()
    ck.write_bytes(b"x")
    name = f"ckpt:{ck}"
    cat = seats.seat_catalog([name], {name: 1700, "random": 1100})
    nets = [e for e in cat if e["group"] == "Networks" and e["name"] != seats.BC_HOUOU]
    assert [e["name"] for e in nets] == [name]
    assert str(ck) in nets[0]["long"]


def test_mortal_unavailable_without_env(monkeypatch, tmp_path, no_packaged_nets):
    pytest.importorskip("torch")  # without torch the reason is "needs torch" instead
    w = tmp_path / "mortal3.pth"
    w.write_bytes(b"x")
    monkeypatch.delenv("MORTAL_DIR", raising=False)
    (e,) = [
        e
        for e in seats.seat_catalog([f"mortal:{w}"], {})
        if e["group"] == "Networks" and e["name"] != seats.BC_HOUOU
    ]
    assert e["available"] is False and "MORTAL_DIR" in e["reason"]


def test_mortal_found_next_to_its_weights_without_env(monkeypatch, tmp_path, no_packaged_nets):
    """ext/weights/x.pth + ext/Mortal/mortal/libriichi.so: no MORTAL_DIR needed (#123)."""
    pytest.importorskip("torch")
    (tmp_path / "weights").mkdir()
    w = tmp_path / "weights" / "mortal3.pth"
    w.write_bytes(b"x")
    mortal = tmp_path / "Mortal" / "mortal"
    mortal.mkdir(parents=True)
    (mortal / "libriichi.so").write_bytes(b"")
    monkeypatch.delenv("MORTAL_DIR", raising=False)
    (e,) = [
        e
        for e in seats.seat_catalog([f"mortal:{w}"], {})
        if e["group"] == "Networks" and e["name"] != seats.BC_HOUOU
    ]
    assert e["available"] is True, e["reason"]
    from mahjong_playground.mjai_bots import find_mortal_dir

    assert find_mortal_dir(str(w)) == str(mortal)


def test_missing_network_file_unavailable(no_packaged_nets):
    (e,) = [
        e
        for e in seats.seat_catalog(["ckpt:/nope/best.pt"], {})
        if e["group"] == "Networks" and e["name"] != seats.BC_HOUOU
    ]
    assert e["available"] is False and "not found" in e["reason"]


def test_new_with_registry_bots_plays():
    s = Session()
    s.new({"seed": 4, "seats": ["riichi-book-one", "tanyao-only", "coward", "random"]})
    assert [a.name for a in s.table.agents] == ["riichi-book-one", "tanyao-only", "coward",
                                                "random"]  # fmt: skip
    play_out(s)
    assert s.game.over


@pytest.mark.parametrize("content", [b"not a checkpoint", b""])
def test_corrupt_checkpoint_is_400_reason(tmp_path, content):
    pytest.importorskip("torch")
    bad = tmp_path / "bad.pt"
    bad.write_bytes(content)
    with pytest.raises(ValueError) as e:
        server.make_agent(f"ckpt:{bad}", 0)
    assert "could not load" in str(e.value) and "unknown seat kind" not in str(e.value)


def test_wrong_format_checkpoint_is_not_unknown_kind(tmp_path):
    torch = pytest.importorskip("torch")
    bad = tmp_path / "dict.pt"
    torch.save({"something": 1}, bad)
    with pytest.raises(ValueError) as e:
        server.make_agent(f"ckpt:{bad}", 0)
    assert "could not load" in str(e.value)


def test_new_with_bad_seat_keeps_game(monkeypatch):
    monkeypatch.delenv("MORTAL_DIR", raising=False)
    s = Session()
    before = s.game
    with pytest.raises(ValueError):
        s.new({"seats": ["human", "mortal:/nope.pth", "random", "random"]})
    with pytest.raises(ValueError):
        s.new({"seats": ["human", "no-such-bot", "random", "random"]})
    assert s.game is before


def test_http_bots_and_eloworld(tmp_path):
    from mahjong_playground.arena import pair_jobs, run

    d = tmp_path / "ew"
    d.mkdir()
    run(pair_jobs(["random", "tsumogiri"], range(1)), server.DEFAULT_RULES, 1,
        str(d / "games.jsonl"))  # fmt: skip
    for folder, available in ((d, True), (tmp_path / "missing", False)):
        httpd = server.serve(port=0, open_browser=False, eloworld=str(folder), extra_bots=[])
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        try:
            bots = json.load(urllib.request.urlopen(base + "/api/bots"))["bots"]
            assert set(BOTS) <= {b["name"] for b in bots}
            ew = json.load(urllib.request.urlopen(base + "/api/eloworld?mode=global"))
            assert ew["available"] is available
            if available:
                assert {r["bot"] for r in ew["rows"]} == {"random", "tsumogiri"}
                h = json.load(urllib.request.urlopen(base + "/api/eloworld?mode=h2h&bots=random"))
                assert h["bots"] == ["random"]
                with pytest.raises(urllib.error.HTTPError) as e:
                    urllib.request.urlopen(base + "/api/eloworld?bots=nobody")
                assert e.value.code == 400
        finally:
            httpd.shutdown()
            httpd.server_close()


def test_step_bot_normalises_policy_and_q_info():
    from mahjong_playground.actions import action_name
    from mahjong_playground.web.server import normalise_info

    pol = normalise_info({"value": 0.2, "policy": [[3, 0.5], [80, 0.3]]})
    assert pol == {"kind": "policy", "value": 0.2,
                   "top": [{"action": 3, "name": action_name(3), "p": 0.5},
                           {"action": 80, "name": action_name(80), "p": 0.3}]}  # fmt: skip
    q = normalise_info({"q": [(3, 0.1), (7, 0.9), (80, 0.5), (9, -1.0)]})
    assert q["kind"] == "q" and [t["action"] for t in q["top"]] == [7, 80, 3]
    assert q["top"][0] == {"action": 7, "name": action_name(7), "q": 0.9}
    heur = {"shanten": 1, "defending": False, "candidates": [{"action": 4}]}
    assert normalise_info(heur)["candidates"][0]["name"] == action_name(4)
    assert normalise_info(None) is None


def test_session_shows_policy_info_for_a_policy_seat(monkeypatch):
    s = Session()
    s.new({"seed": 6, "seats": ["random"] * 4})

    class Stub(server.Agent):
        name = "stub"

        def act(self, obs, mask):
            a = next(x for x in range(81) if mask >> x & 1)
            self.last_info = {"value": 0.1, "policy": [[a, 0.9]]}
            return a

    for p in range(4):
        stub = Stub()
        stub.reset(p, s.game.rules)
        s.table.agents[p] = stub
    infos = []
    for _ in range(200):
        if not s.step_bot():
            break
        infos += [m["info"] for m in s.last if m and m.get("info")]
    assert infos and all(i["kind"] == "policy" for i in infos)


# --- log downloads in three formats, mjai open (#71, #72) ---------------------------------


def _get(base, path):
    return urllib.request.urlopen(base + path)


def test_log_formats_download():
    httpd = server.serve(port=0, open_browser=False)
    s = server.SESSION
    s.new({"seed": 5, "seats": ["heuristic"] * 4})
    while len(s.game.history) < 2:  # two finished rounds, the third under way
        if s.round_end:
            s.round_end = None
        s.step_bot()
    for _ in range(5):
        s.step_bot()
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        pg = json.load(_get(base, "/api/log"))
        assert pg["actions"] == json.load(_get(base, "/api/log?format=playground"))["actions"]
        t6 = json.load(_get(base, "/api/log?format=tenhou6"))
        assert len(t6["log"]) == len(s.game.history) == 2
        mj = json.load(_get(base, "/api/log?format=mjai"))
        assert mj[0]["type"] == "start_game"
        with pytest.raises(urllib.error.HTTPError) as e:
            _get(base, "/api/log?format=pdf")
        assert e.value.code == 400
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_replay_loads_mjai_list_and_text():
    from mahjong_playground.mjai import export_log

    g, log = play_game([HeuristicAgent() for _ in range(4)], seed=6)
    events = export_log(log)
    text = "\n".join(json.dumps(e) for e in events)
    for payload in (events, {"mjai": text}):
        s = Session()
        s.load_replay(payload)
        s.seek(10**6)
        v = s.view()
        assert v["mode"] == "replay" and v["length"] > 0
        gl = s.replay["log"]
        g2 = gl.new_game()
        for x in gl.actions:
            g2.step(x >> 7, x & 127)
        assert g2.scores == g.scores


def test_replay_rejects_garbage():
    s = Session()
    with pytest.raises(ValueError):
        s.load_replay({"mjai": "not json"})
    with pytest.raises((ValueError, KeyError, TypeError)):
        s.load_replay([1, 2, 3])


def test_static_files_served():
    httpd = server.serve(port=0, open_browser=False)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        html = urllib.request.urlopen(base + "/").read().decode()
        for name in ("results.js", "analyze.js", "sound.js", "scenario.js", "room.js", "app.js"):
            assert f'src="{name}"' in html
            r = urllib.request.urlopen(f"{base}/{name}")
            assert r.status == 200 and "javascript" in r.headers["Content-Type"]
        assert 'id="results-view"' in html and 'data-view="results"' in html
        assert 'data-view="results" aria-pressed="false">Elo World</button>' in html
        assert "https://www.youtube.com/watch?v=DpXy041BIlA" in html and "suckerpinch" in html
        assert 'id="analyze-view"' in html and 'data-view="analyze"' in html
        assert 'id="room-body"' in html  # the Room panel (#149)
        assert html.index('src="room.js"') < html.index('src="app.js"')  # rooms route app's api()
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_replay_round_end_names_the_loser_on_ron():
    for seed in range(40):  # find a heuristic game with a ron
        _g, log = play_game([HeuristicAgent() for _ in range(4)], seed=seed)
        s = Session()
        s.load_replay(log.to_dict())
        for i in range(1, len(log.actions) + 1):
            s.seek(i)
            re = s.view()["round_end"]
            if re and re["kind"] == "ron":
                assert 0 <= re["loser"] < 4 and re["loser"] not in re["winners"]
                assert re["hands"] and "tenpai" in re
                return
    pytest.fail("no ron found")


def _http(base: str, method: str, path: str, body=None):
    data = None if method == "GET" else json.dumps(body or {}).encode()
    try:
        r = urllib.request.urlopen(urllib.request.Request(base + path, data=data))
        return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def test_dispatch_matches_http():
    # the website's worker calls dispatch(); the local server must answer the same (#129)
    from mahjong_playground.wall_analysis import wall_for_seed
    from mahjong_playground.web.api import dispatch

    cfg = {"seed": 4, "seats": ["heuristic"] * 4}
    calls = [("POST", "/api/new", cfg), ("POST", "/api/step", {}), ("POST", "/api/step", {}),
             ("POST", "/api/step", {}), ("GET", "/api/state", None), ("GET", "/api/bots", None),
             ("GET", "/api/eloworld?mode=global", None),
             ("POST", "/api/analyze", {"text": json.dumps(wall_for_seed(3))}),
             ("POST", "/api/act", {"seat": 0, "action": 999}),
             ("GET", "/api/nothing", None), ("POST", "/api/nothing", {})]  # fmt: skip
    httpd = server.serve(port=0, open_browser=False)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        via_http = [_http(base, m, p, b) for m, p, b in calls]
    finally:
        httpd.shutdown()
        httpd.server_close()
    s = Session()
    via_dispatch = []
    for m, p, b in calls:
        path, _, q = p.partition("?")
        query = urllib.parse.parse_qs(q)
        status, obj = dispatch(s, server.STORE, m, path, query, b)
        via_dispatch.append((status, json.loads(json.dumps(obj))))
    assert [c for c, _ in via_dispatch] == [200] * 8 + [400, 404, 404]
    assert via_dispatch == via_http


def test_view_for_a_given_seat():
    s = Session()
    s.new({"seed": 2, "seats": ["human", "human", "heuristic", "heuristic"], "reveal": False})
    v0, v1 = s.view(), s.view(1)
    assert v0["viewer"] == 0 and v1["viewer"] == 1
    seats0, seats1 = v0["state"]["seats"], v1["state"]["seats"]
    assert seats0[0]["hand"] and seats1[1]["hand"]
    assert seats1[0]["hand"] is None and seats0[1]["hand"] is None  # each sees only their own


def test_static_paths_are_relative():
    # the website lives under /mahjong-playground/: absolute paths break there (#129)
    from pathlib import Path

    static = Path(server.__file__).parent / "static"
    html = (static / "index.html").read_text()
    assert 'src="/' not in html and 'href="/' not in html
    for js in static.glob("*.js"):
        text = js.read_text()
        assert "`/tiles" not in text and 'fetch("/' not in text, js.name
    for css in static.glob("*.css"):
        assert "url(/" not in css.read_text(), css.name


# --- move review (#129) ------------------------------------------------------------------


def _played_log(seed: int, steps: int = 80) -> dict:
    from mahjong_playground.agents import HeuristicAgent
    from mahjong_playground.runner import Table

    table = Table([HeuristicAgent() for _ in range(4)], seed=seed)
    for _ in range(steps):
        table.step()
    return table.log.to_dict()


def test_review_route_play_and_replay():
    s = Session()
    s.reviewer.n = 16
    s.new({"seed": 3, "seats": ["human", "heuristic", "heuristic", "heuristic"]})
    for _ in range(40):
        s.step_bot()
        v = s.view()
        if v.get("legal", {}).get("0"):
            s.act(0, v["legal"]["0"][0]["action"])
    status, got = dispatch(s, None, "GET", "/api/review", {"seat": ["0"]}, None)
    assert status == 200 and got["seat"] == 0 and got["total"] >= 0
    s.reviewer.wait(60)
    _, got = dispatch(s, None, "GET", "/api/review", {"seat": ["0"]}, None)
    n = len(s.table.log.actions)
    assert all(m["index"] < n for m in got["marks"])
    assert got["done"] == got["total"] and not got["running"]
    json.dumps(got)
    s.load_replay(_played_log(4))
    _, got = dispatch(s, None, "GET", "/api/review", {"seat": ["1"]}, None)
    assert got["seat"] == 1 and got["total"] > 0


def test_review_switching_game_drops_old_results():
    from mahjong_playground.log import GameLog
    from mahjong_playground.web.review import game_key

    s = Session()
    s.reviewer.n = 8
    a, b = _played_log(5), _played_log(6)
    s.load_replay(a)
    dispatch(s, None, "GET", "/api/review", {"seat": ["0"]}, None)
    s.load_replay(b)
    _, got = dispatch(s, None, "GET", "/api/review", {"seat": ["0"]}, None)
    key_b = game_key(GameLog.from_dict(b))
    assert got["key"] == key_b
    assert all(j["key"] == key_b for j in s.reviewer.queued())
    s.reviewer.wait(120)
    _, got = dispatch(s, None, "GET", "/api/review", {"seat": ["0"]}, None)
    assert got["key"] == key_b and got["done"] == got["total"]


def test_review_panel_in_the_gui():
    from pathlib import Path

    static = Path(server.__file__).parent / "static"
    html = (static / "index.html").read_text()
    for el in (
        'id="review-panel"',
        'id="judge"',
        'id="review-seat"',
        'id="review-status"',
        'id="review-current"',
        'id="review-list"',
        "Judge moves",
    ):
        assert el in html, el
    js = (static / "app.js").read_text()
    assert '"mjp.judge.play"' in js and '"mjp.judge.replay"' in js
    assert "/api/review" in js


def test_views_carry_the_round():
    s = Session()
    s.new({"seed": 2, "seats": ["heuristic"] * 4})
    assert s.view()["round"] == 0
    s.load_replay(_played_log(4, 600))
    gl = s.replay["log"]
    g = gl.new_game()
    for i, x in enumerate(gl.actions):
        if g.step(x >> 7, x & 127) is not None:
            s.seek(i + 1)  # the board shows the next round (the result sits on top)
            assert s.view()["round"] == len(g.history)
            s.seek(i)
            assert s.view()["round"] == len(g.history) - 1
            break
    else:
        raise AssertionError("no round ended")


def test_gui_session_with_cheater_seat(tmp_path, monkeypatch):
    from test_numpy_net import tiny_npz

    from mahjong_playground.train import numpy_net

    tiny_npz(tmp_path / "cheat.npz", label="Cheater: sees everything", desc="sees all")
    monkeypatch.setattr(numpy_net, "NETS_DIR", tmp_path)
    s = Session()
    s.new({"seed": 2, "seats": ["human", "net:cheat", "heuristic", "heuristic"]})
    play_out(s)
    assert s.game.over
    (e,) = [e for e in seats.seat_catalog([], {}) if e["name"] == "net:cheat"]
    assert "sees everything" in e["long"] and "reveal hidden tiles" in e["long"]


def test_catalog_marks_cheaters(tmp_path, monkeypatch):
    # Elo World rows of cheaters carry a mark (cheating-networks design)
    from test_numpy_net import tiny_npz

    from mahjong_playground.train import numpy_net

    tiny_npz(tmp_path / "cheat.npz", label="Cheater: sees everything")
    tiny_npz(tmp_path / "honest.npz", oracle=False, label="Network: honest")
    monkeypatch.setattr(numpy_net, "NETS_DIR", tmp_path)
    cat = {e["name"]: e for e in seats.seat_catalog([], {})}
    assert cat["net:cheat"]["cheater"] and cat["cheat-houou"]["cheater"]
    assert not cat["net:honest"]["cheater"] and not cat["heuristic"]["cheater"]


def test_round_end_names_its_own_round_for_review_marks():
    # the finished hand stays on the table after the game counts the next round; its review
    # marks (tagged with the round they were made in) must still match it
    s = Session()
    s.new({"seed": 1, "seats": ["heuristic"] * 4})
    before = s.view()["round"]
    while not s.round_end:
        assert s.step_bot()
    v = s.view()
    assert v["round"] == before + 1
    assert v["round_end"]["round"] == before

    _g, log = play_game([HeuristicAgent() for _ in range(4)], seed=1)
    s = Session()
    s.load_replay(log.to_dict())
    for i in range(1, len(log.actions) + 1):
        s.seek(i)
        v = s.view()
        if v["round_end"]:
            assert v["round_end"]["round"] == v["round"] - 1
            return
    pytest.fail("no round end in the replay")
