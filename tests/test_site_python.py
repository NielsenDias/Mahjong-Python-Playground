"""Website behaviour on the Python side: results snapshot, browser fetch, odds jobs (#129)."""

import json
import sys
from pathlib import Path

import pytest

from mahjong_playground import native
from mahjong_playground.arena.match import rules_key
from mahjong_playground.config import DEFAULT_RULES
from mahjong_playground.importers import ImportError_, fetch
from mahjong_playground.importers.fetch import GameRef, fetch_record
from mahjong_playground.web import seats
from mahjong_playground.web.api import dispatch
from mahjong_playground.web.results import H2H_WEB, ResultsStore, SnapshotStore, write_snapshot
from mahjong_playground.web.server import Session

ROOT = Path(__file__).parents[1]


@pytest.fixture(scope="module")
def tourney(tmp_path_factory):
    from mahjong_playground.arena import pair_jobs, run

    d = tmp_path_factory.mktemp("ew")
    run(pair_jobs(["random", "tsumogiri"], range(1)), DEFAULT_RULES, 1, str(d / "games.jsonl"))
    return d


def test_snapshot_round_trip(tourney, tmp_path):
    out = tmp_path / "eloworld.json"
    snap = write_snapshot(str(tourney), str(out))
    assert snap["rules"] == rules_key(DEFAULT_RULES) and snap["created"]
    want = ResultsStore(str(tourney)).view(["random"], "global")
    got = SnapshotStore(str(out)).view(["random"], "global")
    want.pop("dir"), got.pop("dir")
    assert got == want
    assert SnapshotStore(str(out)).bots() == ResultsStore(str(tourney)).bots()
    assert SnapshotStore(str(out)).ratings() == ResultsStore(str(tourney)).ratings()


def test_snapshot_prefers_the_tournament_summary(tourney, tmp_path):
    summary = ResultsStore(str(tourney))._global_summary()
    src = tmp_path / "src"
    src.mkdir()
    (src / "summary.json").write_text(json.dumps(dict(summary, games=12345)))
    snap = write_snapshot(str(src), str(tmp_path / "out.json"))
    assert snap["games"] == 12345 and snap["leaderboard"] == summary["leaderboard"]


def test_snapshot_leaves_out_private_bots(tourney, tmp_path):
    # e.g. the owner's "plays like you" network: rated locally, never published
    snap = write_snapshot(str(tourney), str(tmp_path / "out.json"), exclude=["tsumogiri"])
    m = snap["matrix"]
    assert [r["bot"] for r in snap["leaderboard"]] == ["random"] and m["bots"] == ["random"]
    assert all(len(m[k]) == 1 and len(m[k][0]) == 1 for k in ("share", "points", "games"))
    assert "tsumogiri" not in (tmp_path / "out.json").read_text()


def test_snapshot_h2h_says_download(tourney, tmp_path):
    out = tmp_path / "eloworld.json"
    write_snapshot(str(tourney), str(out))
    with pytest.raises(ValueError, match="download the app"):
        SnapshotStore(str(out)).view(["random"], "h2h")
    status, obj = dispatch(Session(), SnapshotStore(str(out)), "GET", "/api/eloworld",
                           {"mode": ["h2h"]}, None)  # fmt: skip
    assert (status, obj) == (400, {"error": H2H_WEB})


def test_missing_snapshot_is_unavailable(tmp_path):
    assert SnapshotStore(str(tmp_path / "nope.json")).available() is False


def test_browser_riichicity_shows_guide(monkeypatch):
    monkeypatch.setattr(fetch.sys, "platform", "emscripten")
    with pytest.raises(ImportError_, match=r"rc\.honk\.li"):
        fetch_record(GameRef("riichicity", "d1qevh46mcid4gc9cop0"),
                     lambda u, d: pytest.fail("no request from the browser"))  # fmt: skip


class _FakeXHR:
    def __init__(self, fail):
        self.fail, self.timeout, self.status, self.statusText = fail, 0, 200, "OK"
        self.responseText = "<mjloggm/>"

    def open(self, method, url, sync):
        pass

    def overrideMimeType(self, mime):
        pass

    def send(self):
        if self.fail:
            raise RuntimeError("NetworkError: Failed to execute 'send' on 'XMLHttpRequest'")


def _fake_js(monkeypatch, fail):
    import types

    made = []

    def new():
        made.append(_FakeXHR(fail))
        return made[-1]

    js = types.SimpleNamespace(XMLHttpRequest=types.SimpleNamespace(new=new))
    monkeypatch.setitem(sys.modules, "js", js)
    monkeypatch.setattr(fetch.sys, "platform", "emscripten")
    return made


def test_browser_network_error_names_the_site(monkeypatch):
    _fake_js(monkeypatch, fail=True)
    with pytest.raises(ImportError_, match="could not get the game from tenhou.net: Network"):
        fetch.fetch_record(fetch.GameRef("tenhou", "2024010100gm-00a9-0000-12345678"))


def test_browser_fetch_has_a_timeout(monkeypatch):
    made = _fake_js(monkeypatch, fail=False)
    fetch.http_get("https://tenhou.net/0/log/?x", timeout=20)
    assert made[0].timeout == 20000


def test_browser_network_seats_say_app(monkeypatch):
    monkeypatch.setattr(seats.sys, "platform", "emscripten")
    ok, why = seats.network_status("ckpt:runs/ppo/last.pt")
    assert not ok and "full app" in why


def test_browser_lists_rated_networks_greyed_out(monkeypatch):
    # the Elo World snapshot rates networks the website can't run: they are listed, not
    # playable, and say why; the Houou network plays in numpy and carries its rating
    monkeypatch.setattr(seats.sys, "platform", "emscripten")
    mortal = "mortal:/w/mortal_582500.pth"
    ratings = {mortal: 1840, seats.BC_HOUOU_SOURCE: 1780, "random": 1050}
    cat = {e["name"]: e for e in seats.seat_catalog([], ratings)}
    assert cat[mortal]["available"] is False and cat[mortal]["note"] == "app only"
    assert "full app" in cat[mortal]["reason"]
    assert seats.BC_HOUOU_SOURCE not in cat  # shown once, as the playable numpy seat
    assert cat[seats.BC_HOUOU]["available"] and cat[seats.BC_HOUOU]["elo"] == 1780
    assert cat["random"]["note"] == ""


def test_committed_snapshot_is_current_rules():
    snap = json.loads((ROOT / "site" / "data" / "eloworld.json").read_text())
    assert snap["rules"] == rules_key(DEFAULT_RULES) and snap["leaderboard"]
    assert set(snap["matrix"]) >= {"bots", "share", "points", "games"}


needs_core = pytest.mark.skipif(not native.available(), reason="needs the C++ core")


# --- odds as jobs split over browser workers ------------------------------------------

from mahjong_playground.log import rules_from_dict  # noqa: E402
from mahjong_playground.web.odds_job import merge_odds, odds_job, position_json  # noqa: E402


def _session_mid_round() -> Session:
    s = Session()
    s.new({"seed": 3, "seats": ["heuristic"] * 4})
    for _ in range(12):
        s.step_bot()
    return s


@needs_core
def test_odds_job_single_part_matches_compute():
    from mahjong_playground import odds

    pos, _ = _session_mid_round().odds_position()
    got = merge_odds([odds_job({"pos": position_json(pos), "part": 0, "parts": 1})])
    live = odds.compute(pos, n=192, seed=len(pos["actions"]), threads=1)
    wall = odds.compute(dict(pos, actions=[]), n=256, reshuffle=False, eps=0.1,
                        full_game=False, threads=1)  # fmt: skip
    assert got["win"] == pytest.approx(live["win"]) and got["n"] == live["n"]
    assert got["first"] == pytest.approx(live["first"])
    assert got["wall"]["win"] == pytest.approx(wall["win"]) and got["wall"]["n"] == 256
    assert got["available"] is True and got["hidden"] is False


@needs_core
def test_odds_jobs_split_the_playouts():
    pos, _ = _session_mid_round().odds_position()
    pj = position_json(pos)
    parts = [odds_job({"pos": pj, "part": i, "parts": 3}) for i in range(3)]
    got = merge_odds(parts)
    assert got["n"] == 192 and got["wall"]["n"] == 3 * 86
    assert all(0 <= x <= 1 for x in got["win"]) and sum(got["win"]) + got["draw"] >= 0.99


def test_merge_weights_by_n():
    a = {"n": 1, "sums": {"win": [1, 0, 0, 0], "first": [1, 0, 0, 0], "deal_in": [0] * 4,
                          "avg_rank": [1, 2, 3, 4], "draw": 0},
         "wall": {"n": 1, "win": [1, 0, 0, 0], "draw": 0}}  # fmt: skip
    b = {"n": 3, "sums": {"win": [0, 3, 0, 0], "first": [0, 3, 0, 0], "deal_in": [0] * 4,
                          "avg_rank": [6, 3, 9, 12], "draw": 0},
         "wall": {"n": 3, "win": [0, 0, 3, 0], "draw": 0}}  # fmt: skip
    m = merge_odds([a, b])
    assert m["win"] == [0.25, 0.75, 0, 0] and m["avg_rank"] == [1.75, 1.25, 3.0, 4.0]
    assert m["wall"]["win"] == [0.25, 0, 0.75, 0] and m["n"] == 4


def test_odds_position_route_is_json():
    s = _session_mid_round()
    status, obj = dispatch(s, None, "GET", "/api/odds_position", {}, None)
    if not native.available():
        assert obj == {"available": False}
        return
    assert status == 200 and obj["available"]
    back = json.loads(json.dumps(obj))
    assert rules_from_dict(back["pos"]["rules"]) == s.table.rules
    assert back["key"][3] == len(back["pos"]["actions"])


def test_review_jobs_route_is_json():
    s = _session_mid_round()
    for _ in range(60):
        s.step_bot()
    status, obj = dispatch(s, None, "GET", "/api/review_jobs", {"seat": ["0"]}, None)
    assert status == 200 and obj["seat"] == 0
    back = json.loads(json.dumps(obj))
    assert back["total"] == len(back["jobs"])
    for j in back["jobs"]:
        assert j["n"] == 192 and j["id"].startswith(back["key"])
        assert {"index", "round", "kind", "slot", "action"} <= set(j["decision"])
