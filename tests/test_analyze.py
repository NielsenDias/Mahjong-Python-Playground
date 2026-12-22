"""Analyze tab: detect pasted walls and logs, favourability per round and account (#132)."""

import json
import threading
import urllib.error
import urllib.request

import pytest

from mahjong_playground import odds
from mahjong_playground.agents import HeuristicAgent
from mahjong_playground.config import DEFAULT_RULES
from mahjong_playground.exporters import export_tenhou6
from mahjong_playground.importers.paishan import to_paishan
from mahjong_playground.mjai import export_log
from mahjong_playground.runner import play_game
from mahjong_playground.wall_analysis import wall_for_seed
from mahjong_playground.web import server
from mahjong_playground.web.analyze import analyze


def _log(seed):
    return play_game([HeuristicAgent() for _ in range(4)], DEFAULT_RULES, seed)[1]


def test_wall_string_gives_four_seats():
    r = analyze(to_paishan(wall_for_seed(3), 0))
    assert r["kind"] == "wall" and r["format"] == "majsoul-wall" and r["verified_order"]
    rnd = r["games"][0]["rounds"][0]
    assert rnd["known"] == 136 and len(rnd["seats"]) == 4 and rnd["result"] is None
    assert all(len(s["hand"]) >= 13 for s in rnd["seats"])  # decoded hands, to check by eye


def test_wall_dealer_option_moves_the_deal():
    s = to_paishan(wall_for_seed(3), 2)
    a = analyze(s, {"dealer": 2})["games"][0]["rounds"][0]
    b = analyze(s)["games"][0]["rounds"][0]
    assert a["dealer"] == 2 and a["seats"][2]["hand"] == b["seats"][0]["hand"]


def test_tenhou6_games_and_accounts():
    recs = [export_tenhou6(_log(s)) for s in (0, 1)]
    for i, rec in enumerate(recs):
        rec["name"] = ["Ann", "Bo", "Cy", f"Dee{i}"]
    r = analyze("\n".join(json.dumps(x) for x in recs), {"aliases": {"Dee1": "Dee0"}})
    assert r["kind"] == "games" and r["format"] == "tenhou6" and len(r["games"]) == 2
    accounts = {a["name"]: a for a in r["accounts"]}
    assert set(accounts) == {"Ann", "Bo", "Cy", "Dee0"} and accounts["Dee0"]["games"] == 2
    assert accounts["Ann"]["fair_deal"]["rounds"] == accounts["Ann"]["rounds"]
    g = r["games"][0]
    rnd = g["rounds"][0]
    assert rnd["start"] == 0 and rnd["known"] < 136 and rnd["result"]["kind"]
    assert g["rounds"][1]["start"] > 0 and len(g["totals"]) == 4
    assert g["log"]["actions"]  # replayable in the Play tab


def test_json_array_of_tenhou6_records():
    rec = export_tenhou6(_log(2))
    assert len(analyze(json.dumps([rec, rec]))["games"]) == 2


def test_mjai_and_playground_and_int_wall():
    gl = _log(4)
    assert analyze("\n".join(json.dumps(e) for e in export_log(gl)))["format"] == "mjai"
    r = analyze(gl.to_json())
    assert r["format"] == "playground" and r["games"][0]["rounds"][0]["known"] == 136
    assert analyze(json.dumps(wall_for_seed(0)))["format"] == "engine-wall"


def test_repeated_bot_names_are_kept_apart():
    r = analyze(_log(5).to_json())
    assert len({a["name"] for a in r["accounts"]}) == 4


@pytest.mark.parametrize("bad", ["", "hello", "{}", "[1,2,3]", '{"log": [[1]]}', "[1]" * 3])
def test_analyze_rejects_garbage(bad):
    with pytest.raises(ValueError):
        analyze(bad)


def test_too_many_games():
    rec = export_tenhou6(_log(0))
    with pytest.raises(ValueError, match="20"):
        analyze(json.dumps([rec] * 21))


def test_without_native_core(monkeypatch):
    monkeypatch.setattr(odds, "available", lambda: False)
    r = analyze(json.dumps(wall_for_seed(0)))
    rnd = r["games"][0]["rounds"][0]
    assert rnd["favour"] is None and len(rnd["seats"]) == 4 and not r["odds_available"]


def test_api_analyze_endpoint():
    httpd = server.serve(port=0, open_browser=False)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/api/analyze"

    def post(body):
        req = urllib.request.Request(url, json.dumps(body).encode(), method="POST")
        return json.loads(urllib.request.urlopen(req).read())

    try:
        assert post({"text": json.dumps(wall_for_seed(1))})["kind"] == "wall"
        with pytest.raises(urllib.error.HTTPError) as e:
            post({"text": "x"})
        assert e.value.code == 400 and "error" in json.loads(e.value.read())
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_aliases_rename_unnamed_seats():
    _g, gl = play_game([HeuristicAgent() for _ in range(4)], DEFAULT_RULES, 6)
    text = "\n".join(json.dumps(e) for e in export_log(gl))
    r = analyze(text, {"aliases": {"Game 1 seat 0": "Me"}})
    assert "Me" in {a["name"] for a in r["accounts"]}
    assert r["games"][0]["names"][0] == "Me"


def test_truncated_log_error_is_short_and_names_json():
    text = json.dumps(export_tenhou6(_log(0)))[:-200]
    with pytest.raises(ValueError) as e:
        analyze(text)
    msg = str(e.value)
    assert "JSON" in msg and len(msg) < 300


@pytest.mark.parametrize("bad", ["1m" * 135, "1m" * 5 + "2m" * 131, "0z" + "1m" * 135])
def test_bad_wall_error_counts_tiles(bad):
    with pytest.raises(ValueError, match=r"read \d+") as e:
        analyze(bad)
    assert len(str(e.value)) < 300


def test_replay_index_lands_on_the_round_not_the_last_result():
    from mahjong_playground.web.server import Session

    r = analyze(_log(1).to_json())
    g = r["games"][0]
    s = Session()
    s.load_replay(g["log"])
    for rnd in g["rounds"]:
        s.seek(rnd["replay_at"])
        assert s.view()["round_end"] is None


# --- game links and Tenhou mjlogs (#129) ---------------------------------------------

from pathlib import Path  # noqa: E402

from mahjong_playground.importers import ImportError_  # noqa: E402
from mahjong_playground.web import analyze as analyze_mod  # noqa: E402

MJLOG_ID = "2026122000gm-00a9-0000-40448f13"
MJLOG = (Path(__file__).parent / "data" / "mjlog" / f"{MJLOG_ID}.xml").read_text()
MS_LINK = (
    "https://mahjongsoul.game.yo-star.com/?paipu=240917-b1185045-5828-4dc1-92ae-b7389efc18eb"
    "_a829350868"
)


def _fake_fetch(monkeypatch, calls=None):
    def fetch(ref):
        if calls is not None:
            calls.append(ref)
        if ref.client == "majsoul":
            from mahjong_playground.importers.fetch import MAJSOUL_HELP

            raise ImportError_(MAJSOUL_HELP)
        return "mjlog", MJLOG

    monkeypatch.setattr(analyze_mod, "_fetch", fetch)


@pytest.mark.skipif(not odds.available(), reason="needs the C++ core")
def test_analyze_tenhou_link_fetches_and_uses_seed_walls(monkeypatch):
    calls = []
    _fake_fetch(monkeypatch, calls)
    r = analyze(f"https://tenhou.net/0/?log={MJLOG_ID}&tw=1")
    assert [c.id for c in calls] == [MJLOG_ID]
    assert r["format"] == "mjlog" and r["source"] == {"client": "tenhou", "id": MJLOG_ID}
    g = r["games"][0]
    assert g["wall_source"] == "tenhou-seed"
    assert all(rd["known"] == 136 and rd["favour"]["n"] == 256 for rd in g["rounds"])
    assert g["names"][0] and g["names"] != ["Game 1 seat 0"] * 4


def test_analyze_pasted_mjlog_xml():
    r = analyze(MJLOG)
    assert r["format"] == "mjlog" and len(r["games"]) == 1
    assert len(r["games"][0]["rounds"]) == MJLOG.count("<INIT")
    assert "source" not in r


def test_analyze_majsoul_link_explains_userscript(monkeypatch):
    _fake_fetch(monkeypatch)
    with pytest.raises(ValueError, match="userscript"):
        analyze(MS_LINK)


def test_analyze_fetch_failure_is_a_400(monkeypatch):
    from mahjong_playground.web.api import dispatch
    from mahjong_playground.web.server import Session

    def offline(ref):
        raise ImportError_("could not get the game from tenhou.net: no route to host")

    monkeypatch.setattr(analyze_mod, "_fetch", offline)
    status, obj = dispatch(Session(), None, "POST", "/api/analyze", {}, {"text": MJLOG_ID})
    assert status == 400 and "tenhou.net" in obj["error"]


def test_replay_loads_a_tenhou_link_and_an_mjlog(monkeypatch):
    from mahjong_playground.web.server import Session

    _fake_fetch(monkeypatch)
    s = Session()
    s.load_replay({"text": MJLOG_ID})
    assert s.replay["log"].source["wall"] == "tenhou-seed"
    s.load_replay({"mjlog": MJLOG})
    assert len(s.replay["log"].rounds) == MJLOG.count("<INIT")
    with pytest.raises(ValueError, match="userscript"):
        s.load_replay({"text": MS_LINK})


MS_FILE = Path(__file__).parent / "data/majsoul/east_overtime.json"


def test_majsoul_userscript_file_is_analysed():
    r = analyze(MS_FILE.read_text())
    assert r["kind"] == "games" and r["format"] == "majsoul"
    assert len(r["games"][0]["rounds"]) == 5


def test_unknown_majsoul_file_is_named():
    rec = json.dumps({"format": "majsoul-other", "uuid": "x"})
    with pytest.raises(ValueError, match="Mahjong Soul"):
        analyze(rec)


def test_replay_opens_a_majsoul_file():
    s = server.Session()
    s.load_replay(json.loads(MS_FILE.read_text()))
    assert len(s.replay["log"].rounds) == 5


def test_majsoul_userscript_is_offered():
    # the new Mahjong Soul client hides its internals: a document-start userscript, not a
    # bookmarklet (#129)
    static = Path(__file__).parents[1] / "src/mahjong_playground/web/static"
    us = (static / "majsoul-capture.user.js").read_text()
    assert "@run-at       document-start" in us and "mahjongsoul.game.yo-star.com" in us
    assert not (static / "majsoul-helper.js").exists()
    html = (static / "index.html").read_text()
    assert 'href="majsoul-capture.user.js"' in html and "bookmark" not in html.lower()
