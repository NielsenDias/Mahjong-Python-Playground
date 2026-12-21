"""GUI results store: global and head-to-head Elo World views over a games.jsonl cache."""

import json
import os

import pytest

from mahjong_playground.arena import pair_jobs, run, summarize
from mahjong_playground.config import RuleConfig
from mahjong_playground.web.results import ResultsStore

FAST = RuleConfig(game_length="tonpuusen")
BOTS3 = ["random", "tsumogiri", "heuristic"]


def make_results(path, bots=BOTS3, seeds=range(2)):
    os.makedirs(path, exist_ok=True)
    run(pair_jobs(bots, seeds), FAST, 1, os.path.join(path, "games.jsonl"))
    return path


def records(path):
    with open(os.path.join(path, "games.jsonl")) as f:
        return [json.loads(line) for line in f if line.strip()]


@pytest.fixture(scope="module")
def results_dir(tmp_path_factory):
    return make_results(str(tmp_path_factory.mktemp("ew")))


def test_global_matches_summarize(results_dir):
    store = ResultsStore(results_dir, rules=FAST)
    full = summarize(records(results_dir), sorted(BOTS3))
    want = {r["bot"]: r for r in full["leaderboard"]}
    view = store.view(["heuristic", "random"], "global")
    assert [r["bot"] for r in view["rows"]] == [
        b for b in (r["bot"] for r in full["leaderboard"]) if b in ("heuristic", "random")
    ]
    for r in view["rows"]:
        for k in ("elo", "lo", "hi", "avg_rank", "win_rate", "games"):
            assert r[k] == want[r["bot"]][k]
    assert view["matrix"]["bots"] == [r["bot"] for r in view["rows"]]


def test_h2h_uses_only_games_among_picks(results_dir):
    store = ResultsStore(results_dir, rules=FAST)
    view = store.view(["heuristic", "random"], "h2h")
    assert view["mode"] == "h2h"
    assert view["games"] == 4  # one pair, 2 seeds x 2 seatings
    assert all(r["games"] == 8 for r in view["rows"])  # seat-games: 2 seats per game


def test_bots_sorted_by_global_elo(results_dir):
    store = ResultsStore(results_dir, rules=FAST)
    assert store.available()
    rows = store.view(store.bots(), "global")["rows"]
    assert store.bots() == [r["bot"] for r in rows]
    assert set(store.bots()) == set(BOTS3)


def test_stale_rules_ignored(tmp_path):
    d = make_results(str(tmp_path), bots=["random", "tsumogiri"], seeds=range(1))
    rec = records(d)[0]
    rec["key"] = rec["key"].rsplit("#", 1)[0] + "#0000000000"
    rec["seats"] = ["heuristic"] * 4
    with open(os.path.join(d, "games.jsonl"), "a") as f:
        f.write(json.dumps(rec) + "\n")
    store = ResultsStore(d, rules=FAST)
    assert "heuristic" not in store.bots()
    assert store.view(store.bots(), "global")["games"] == 2


def test_missing_dir_unavailable(tmp_path):
    store = ResultsStore(str(tmp_path / "nope"), rules=FAST)
    assert store.available() is False
    assert store.bots() == []


def test_h2h_never_met(results_dir):
    store = ResultsStore(results_dir, rules=FAST)
    view = store.view(["random"], "h2h")
    assert view["rows"][0]["games"] == 0
    assert view["matrix"]["share"] == [[None]]


def test_reload_on_mtime_and_torn_line(tmp_path):
    d = make_results(str(tmp_path), bots=["random", "tsumogiri"], seeds=range(1))
    store = ResultsStore(d, rules=FAST)
    assert store.view(store.bots(), "global")["games"] == 2
    path = os.path.join(d, "games.jsonl")
    rec = records(d)[0]
    rec["key"] = rec["key"].replace("#0#", "#99#")
    with open(path, "a") as f:
        f.write(json.dumps(rec) + "\n")
        f.write('{"seats": [')
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    assert store.view(store.bots(), "global")["games"] == 3


def test_unknown_bot_raises(results_dir):
    store = ResultsStore(results_dir, rules=FAST)
    with pytest.raises(ValueError):
        store.view(["heuristic", "no-such-bot"], "global")
    with pytest.raises(ValueError):
        store.view(["heuristic"], "sideways")


def test_summarize_has_tsumo_rate(results_dir):
    rows = summarize(records(results_dir), sorted(BOTS3))["leaderboard"]
    for r in rows:
        assert 0 <= r["tsumo_rate"] <= r["win_rate"]
