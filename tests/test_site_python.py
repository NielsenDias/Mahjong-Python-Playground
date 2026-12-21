"""Website behaviour on the Python side: results snapshot, browser fetch, odds jobs (#129)."""

import json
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


def test_browser_network_seats_say_app(monkeypatch):
    monkeypatch.setattr(seats.sys, "platform", "emscripten")
    assert seats.network_status("ckpt:runs/bc1/best.pt") == (False, "only in the downloadable app")


def test_committed_snapshot_is_current_rules():
    snap = json.loads((ROOT / "site" / "data" / "eloworld.json").read_text())
    assert snap["rules"] == rules_key(DEFAULT_RULES) and snap["leaderboard"]
    assert set(snap["matrix"]) >= {"bots", "share", "points", "games"}


needs_core = pytest.mark.skipif(not native.available(), reason="needs the C++ core")
