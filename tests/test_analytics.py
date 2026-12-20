"""Game statistics and wall analysis (#53, #54)."""

import csv

from mahjong_playground.agents import HeuristicAgent, RandomAgent, RuleBasedAgent
from mahjong_playground.game import Game
from mahjong_playground.runner import play_game
from mahjong_playground.stats import FIELDS, aggregate, game_stats, main, write_csv
from mahjong_playground.testing import make_wall
from mahjong_playground.wall_analysis import (
    analyze_wall,
    batch,
    seat_draws,
    shuffle_uniformity,
    wall_for_seed,
)


def test_game_stats_consistent_with_history():
    agents = [HeuristicAgent(), RuleBasedAgent("both", seed=1), RandomAgent(2), HeuristicAgent()]
    g, log = play_game(agents, seed=4)
    rows = game_stats(log)
    assert [r["rank"] for r in rows] == [g.ranking.index(p) + 1 for p in range(4)]
    n_rounds = len(g.history)
    assert all(r["rounds"] == n_rounds for r in rows)
    wins = sum(len(h[3].winners) for h in g.history if h[3].kind in ("tsumo", "ron"))
    assert sum(r["wins"] for r in rows) == wins
    assert rows[1]["called_rounds"] > 0  # calls everything
    assert all(r["riichi"] <= r["rounds"] for r in rows)


def test_aggregate_and_csv(tmp_path):
    logs = [play_game([HeuristicAgent(), RandomAgent(s), RandomAgent(s + 1), RandomAgent(s + 2)],
                      seed=s)[1] for s in range(3)]  # fmt: skip
    rows = aggregate(logs)
    by = {r["agent"]: r for r in rows}
    assert by["heuristic"]["games"] == 3 and by["random"]["games"] == 9
    assert abs(sum(by["random"][f"rank_{i}"] for i in range(1, 5)) - 1) < 1e-9
    assert by["heuristic"]["avg_rank"] < by["random"]["avg_rank"]
    path = tmp_path / "s.csv"
    write_csv(rows, str(path))
    with open(path) as f:
        got = list(csv.DictReader(f))
    assert list(got[0]) == FIELDS and len(got) == 2


def test_stats_cli(tmp_path, capsys):
    main(["--play", "2", "--agents", "random,random,tsumogiri,caller",
          "--save-logs", str(tmp_path)])  # fmt: skip
    out = capsys.readouterr().out
    assert out.startswith("agent,games")
    files = sorted(tmp_path.glob("*.json"))
    assert len(files) == 2
    main([str(f) for f in files])
    assert "tsumogiri" in capsys.readouterr().out


def test_wall_analysis_single():
    wall = make_wall(["123m456p789s1122z", "19m19p19s1234567z"], seed=0)
    rows = analyze_wall(wall)
    assert analyze_wall(wall, dealer=1)[1]["rel"] == 0
    assert rows[0]["shanten"] == 0 and rows[0]["draws_to_tenpai"] == 0
    assert rows[1]["shanten"] == 0  # kokushi tenpai
    assert all(-1 <= r["draws_to_tenpai"] <= 18 for r in rows)


def test_seat_draws_match_engine():
    g = Game(seed=3)
    wall = wall_for_seed(3)
    assert g.state.wall == wall
    assert seat_draws(wall, 0)[0] == g.state.drawn[0]
    assert len(seat_draws(wall, 0)) == 18 and len(seat_draws(wall, 3)) == 17


def test_batch_and_uniformity():
    rows = batch(range(20))
    assert [r["seat"] for r in rows] == [0, 1, 2, 3]
    assert all(2 <= r["shanten"] <= 5 and 0 <= r["tenpai_reached"] <= 1 for r in rows)
    u = shuffle_uniformity(300)
    assert abs(u["z"]) < 5  # no gross positional bias
