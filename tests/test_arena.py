import json
import math

import numpy as np
import pytest

from mahjong_playground.arena import (
    BOTS,
    bradley_terry,
    html_report,
    make,
    matrix,
    pair_jobs,
    pairwise,
    ratings,
    resolve,
    run,
    summarize,
    table_jobs,
    text_table,
)
from mahjong_playground.arena.__main__ import main
from mahjong_playground.config import RuleConfig

FAST = RuleConfig(game_length="tonpuusen")


def test_registry():
    assert {"random", "heuristic", "tsumogiri"} <= set(BOTS)
    assert make("random", 3).name == "random"
    assert resolve("random, heuristic,random") == ["random", "heuristic"]
    assert "heuristic" in resolve("tier2")
    assert set(resolve("all")) == set(BOTS)
    with pytest.raises(KeyError):
        resolve("nope")


def test_schedules():
    jobs = pair_jobs(["a", "b", "c"], range(2))
    assert len(jobs) == 3 * 2 * 2
    assert (("a", "b", "a", "b"), 0) in jobs and (("b", "a", "b", "a"), 0) in jobs
    t = table_jobs(["a", "b", "c", "d", "e"], 3, seed=1)
    assert len(t) == 12
    for k in range(3):  # 4 rotations of the same table on the same seed
        four = t[4 * k : 4 * k + 4]
        assert len({s for _, s in four}) == 1
        assert sorted(four[0][0]) == sorted(four[1][0]) and len(set(four[0][0])) == 4
    assert table_jobs(["a", "b", "c", "d", "e"], 3, seed=1) == t


def test_bradley_terry():
    W = np.array([[0.0, 300.0], [100.0, 0.0]])
    elo = bradley_terry(W, prior=0)
    assert math.isclose(elo[0] - elo[1], 400 * math.log10(3), rel_tol=1e-6)
    assert math.isclose(elo.mean(), 1500)
    # unbeaten bot stays finite thanks to the prior; unmet pairs do not matter
    elo = bradley_terry(np.array([[0, 5, 0], [0, 0, 5], [0, 0, 0.0]]))
    assert np.all(np.isfinite(elo)) and elo[0] > elo[1] > elo[2]


def _rec(seats, ranking, points=(30, 10, -10, -30)):
    pts = [0.0] * 4
    for r, p in enumerate(ranking):
        pts[p] = points[r]
    return {"seats": list(seats), "ranking": list(ranking), "points": pts,
            "stats": [dict.fromkeys(("rounds", "wins", "tsumo", "deal_ins", "riichi",
                                     "called_rounds", "win_points"), 0)] * 4}  # fmt: skip


def test_pairwise_skips_self_comparisons():
    r = _rec(("a", "b", "a", "b"), (0, 1, 2, 3))  # a > b > a > b
    W, P = pairwise([r], ["a", "b"])
    assert W.tolist() == [[0, 3], [1, 0]]
    assert P[0, 1] == -P[1, 0]
    m = matrix([r], ["a", "b"])
    assert m["share"][0][1] == 0.75 and m["games"][0][1] == 4 and m["share"][0][0] is None


def test_run_cache_and_report(tmp_path):
    cache = str(tmp_path / "g.jsonl")
    jobs = pair_jobs(["random", "heuristic"], range(2))
    recs = run(jobs, FAST, workers=1, cache=cache)
    assert len(recs) == 4
    assert all(sorted(r["ranking"]) == [0, 1, 2, 3] for r in recs)
    calls = []
    again = run(jobs + pair_jobs(["random", "tsumogiri"], range(1)), FAST, workers=1,
                cache=cache, progress=lambda d, t: calls.append((d, t)))  # fmt: skip
    assert calls[-1] == (2, 2)  # only the new games were played
    assert again[:4] == recs
    bots = ["random", "heuristic", "tsumogiri"]
    rt = ratings(again, bots, bootstrap=20)
    assert rt["heuristic"]["elo"] > rt["random"]["elo"]
    assert rt["heuristic"]["lo"] <= rt["heuristic"]["elo"] <= rt["heuristic"]["hi"]
    s = summarize(again, bots, bootstrap=0)
    assert s["leaderboard"][0]["bot"] == "heuristic"
    assert "heuristic" in text_table(s)
    page = html_report(s)
    assert page.count("<tr>") >= 4 and "Head to head" in page
    json.loads(page.split("id=data>")[1].split("</script>")[0])


def test_parallel_matches_serial():
    jobs = pair_jobs(["random", "tsumogiri"], range(5))
    assert run(jobs, FAST, workers=2) == run(jobs, FAST, workers=1)


def test_cli(tmp_path, capsys):
    out = tmp_path / "ew"
    assert main(["--bots", "random,tsumogiri", "--seeds", "1", "--tonpuusen",
                 "--bootstrap", "0", "--workers", "1", "-o", str(out)]) == 0  # fmt: skip
    assert (out / "report.html").exists() and (out / "summary.json").exists()
    assert "random" in capsys.readouterr().out
    assert main(["--list"]) == 0


def test_profile_pdf(tmp_path):
    pytest.importorskip("matplotlib")
    from mahjong_playground.arena import profile as prof
    from mahjong_playground.arena.match import run
    from mahjong_playground.config import RuleConfig

    jobs = prof.profile_jobs(["random"], [0], "baseline")
    assert len(jobs) == 5 and jobs[0][0] == ("baseline",) * 4
    recs = run(jobs, RuleConfig(game_length="tonpuusen"), workers=1)
    profs = {b: prof.profile(recs, b, "baseline") for b in ("random", "baseline")}
    assert profs["random"]["games"] == 4 and profs["baseline"]["games"] == 4
    assert abs(sum(profs["random"]["ranks"]) - 1) < 1e-9
    prof.write_pdf(str(tmp_path / "p.pdf"), profs, "baseline", {})
    assert (tmp_path / "p.pdf").read_bytes()[:4] == b"%PDF"


def test_extended_stats():
    from mahjong_playground.arena.match import play_job

    rec = play_job((("heuristic",) * 4, 3))
    rows = rec["stats"]
    assert sum(r["dealer_rounds"] for r in rows) == rows[0]["rounds"]
    for r in rows:
        assert r["riichi_wins"] + r["open_wins"] + r["dama_wins"] == r["wins"]
        assert r["tenpai_draws"] <= r["draws"]
        assert sum(r["yaku"].values()) >= r["wins"]


def test_every_bot_has_a_blurb():
    from mahjong_playground.arena.blurbs import BLURBS
    from mahjong_playground.arena.registry import BOTS

    assert set(BOTS) == set(BLURBS)
    assert all(len(b) == 3 and all(b) for b in BLURBS.values())


def test_cache_survives_torn_line(tmp_path):
    from mahjong_playground.arena.match import iter_records, run

    cache = str(tmp_path / "g.jsonl")
    jobs = [(("random",) * 4, s) for s in range(3)]
    run(jobs[:2], workers=1, cache=cache)
    with open(cache, "a") as f:
        f.write('{"seats": ["ran')  # killed mid-write
    run(jobs, workers=1, cache=cache, keep=False)
    assert len(list(iter_records(cache))) == 3
    assert len(run(jobs, workers=1, cache=cache)) == 3


@pytest.mark.parametrize("cut", ['"key": "rand', '"key": "random|x#1#ab"'])
def test_cached_keys_skip_lines_torn_inside_or_after_the_key(tmp_path, cut):
    from mahjong_playground.arena.match import cached_keys

    cache = tmp_path / "g.jsonl"
    cache.write_text('{"a": 1, "key": "k1"}\n{"seats": [], ' + cut)
    assert cached_keys(str(cache)) == {"k1"}  # the torn game is not done: it gets replayed


# --- compact game tables (#126) -------------------------------------------------------


def _mixed_cache(tmp_path):
    cache = str(tmp_path / "g.jsonl")
    bots = ["random", "heuristic", "tsumogiri", "honor-dumper"]
    recs = run(pair_jobs(bots, range(2)) + table_jobs(bots, 2), FAST, workers=1, cache=cache)
    return cache, bots, recs


def test_games_table_summarizes_like_records(tmp_path):
    from mahjong_playground.arena.games import Games

    cache, bots, recs = _mixed_cache(tmp_path)
    g = Games.from_jsonl(cache)
    assert len(g) == len(recs)
    sub = bots[:3]  # a bot outside the list must be ignored the same way
    assert summarize(g, sub, bootstrap=7) == summarize(recs, sub, bootstrap=7)
    assert summarize(Games.from_records(recs), bots, bootstrap=0) == summarize(recs, bots, 0)


def test_games_table_is_compact_and_filters(tmp_path):
    from mahjong_playground.arena.games import Games

    cache, bots, recs = _mixed_cache(tmp_path)
    with open(cache, "a") as f:  # a duplicate and a game under other rules
        f.write(json.dumps(recs[0]) + "\n")
        f.write(json.dumps({**recs[1], "key": recs[1]["key"][:-10] + "0123456789"}) + "\n")
    rk = recs[0]["key"].rsplit("#", 1)[1]
    g = Games.from_jsonl(cache, suffix="#" + rk)
    assert len(g) == len(recs)
    assert g.nbytes / len(g) < 200
    two = g.only({"random", "heuristic"})
    assert len(two) == sum(set(r["seats"]) <= {"random", "heuristic"} for r in recs)
    keys = {recs[0]["key"], recs[2]["key"]}
    assert len(Games.from_jsonl(cache, keys=keys)) == 2


def test_cli_reports_every_cached_game_among_the_bots(tmp_path):
    """A later run with fewer seeds (or an extra bot) still rates on all cached games."""
    out = str(tmp_path / "ew")
    common = ["--tonpuusen", "--bootstrap", "0", "--workers", "1", "-o", out]
    assert main(["--bots", "random,tsumogiri", "--seeds", "2", *common]) == 0
    assert main(["--bots", "random,tsumogiri,honor-dumper", "--seeds", "1", *common]) == 0
    s = json.loads((tmp_path / "ew" / "summary.json").read_text())
    games = {r["bot"]: r["games"] for r in s["leaderboard"]}
    assert s["games"] == 4 + 2 + 2 and games["random"] == 6 * 2
    assert main(["--bots", "random,honor-dumper", "--seeds", "1", *common]) == 0
    s = json.loads((tmp_path / "ew" / "summary.json").read_text())
    assert s["games"] == 2  # only games among those two
