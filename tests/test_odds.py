"""Monte Carlo win odds (GUI indicator)."""

import pytest

from mahjong_playground import native
from mahjong_playground.agents import HeuristicAgent
from mahjong_playground.config import RuleConfig
from mahjong_playground.runner import Table

pytestmark = pytest.mark.skipif(not native.available(), reason="C++ core not built")


def _play_round(t: Table) -> list[int]:
    """Play one round with the table's agents; return its packed actions."""
    g = t.game
    n0, a0 = len(g.history), len(t.log.actions)
    while len(g.history) == n0:
        p = g.to_act()[0]
        mask = g.legal_actions(p)
        a = t.agents[p].act(t.obs[p], mask) if mask & (mask - 1) else mask.bit_length() - 1
        t.apply(p, a, g.state.phase == 1)
    return t.log.actions[a0:]


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_known_wall_without_noise_predicts_the_real_round(seed):
    from mahjong_playground.odds import odds

    t = Table([HeuristicAgent() for _ in range(4)], RuleConfig(), seed)
    o = odds(t.game, [], n=4, reshuffle=False, eps=0.0, full_game=False)
    before = list(t.game.scores)
    _play_round(t)
    r = t.game.history[-1][3]
    want = [1.0 if p in r.winners else 0.0 for p in range(4)]
    assert o["win"] == want
    assert o["delta"] == [float(a - b) for a, b in zip(t.game.scores, before, strict=True)]


def test_odds_mid_round_are_distributions():
    from mahjong_playground.odds import odds

    t = Table([HeuristicAgent() for _ in range(4)], RuleConfig(game_length="tonpuusen"), 7)
    acts = []
    g = t.game
    for _ in range(25):  # a few turns into the first round
        p = g.to_act()[0]
        mask = g.legal_actions(p)
        a = t.agents[p].act(t.obs[p], mask) if mask & (mask - 1) else mask.bit_length() - 1
        t.apply(p, a, g.state.phase == 1)
        acts.append(p << 7 | a)
    o = odds(g, acts, n=64, seed=1, threads=2)
    assert o["n"] == 64
    assert sum(o["first"]) == pytest.approx(1.0)
    assert sum(o["avg_rank"]) == pytest.approx(10.0)
    assert sum(o["win"]) + o["draw"] >= 1.0 - 1e-9  # double ron can push it above 1
    w = odds(g, acts, n=64, seed=1, reshuffle=False, eps=0.1, full_game=False, threads=2)
    assert w["first"] == [0.0] * 4


def test_actions_past_round_end_are_rejected():
    from mahjong_playground.odds import odds

    t = Table([HeuristicAgent() for _ in range(4)], RuleConfig(), 4)
    g = t.game
    start = {"wall": list(g.state.wall), "scores": list(g.scores)}
    acts = _play_round(t)
    from mahjong_playground.game import Game

    g0 = Game(RuleConfig(), 4)
    assert list(g0.state.wall) == start["wall"]
    with pytest.raises(ValueError):
        odds(g0, acts, n=4)


def test_gui_hides_odds_from_a_human_unless_hands_are_shown():
    from mahjong_playground.web.server import Session

    s = Session()
    s.new({"seats": ["human", "heuristic", "heuristic", "heuristic"], "seed": 2})
    pos, visible = s.odds_position()
    assert not visible and s.odds_view(pos, visible)["hidden"]
    s.reveal = True
    pos, visible = s.odds_position()
    v = s.odds_view(pos, visible)
    assert not v["hidden"] and len(v["first"]) == 4 and len(v["wall"]["win"]) == 4
    s.new({"seats": ["heuristic"] * 4, "seed": 2})
    for _ in range(30):
        s.step_bot()
    pos, visible = s.odds_position()
    assert visible and pos["actions"] == s.table.log.actions[s.round_start :]
