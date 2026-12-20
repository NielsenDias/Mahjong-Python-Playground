"""Agent interface, bots, runner and logs (#42, #43, #44, #46)."""

import json

import pytest

from mahjong_playground import Game, GameState, parse_tiles
from mahjong_playground.actions import CHI_HIGH, CHI_LOW, CHI_MID, PASS, PON, RIICHI, RON
from mahjong_playground.agents import (
    Agent,
    HeuristicAgent,
    RandomAgent,
    RuleBasedAgent,
    discard_type,
    dora_from_indicator,
)
from mahjong_playground.engine import SELF
from mahjong_playground.log import GameLog
from mahjong_playground.observation import Observation
from mahjong_playground.runner import Table, play_game
from mahjong_playground.testing import make_wall


def counts_of(s: str) -> list[int]:
    c = [0] * 34
    for tid in parse_tiles(s):
        c[tid >> 2] += 1
    return c


def state_with(hand0: str, draws: str = "", **kw) -> GameState:
    st = GameState()
    st.new_round(wall=make_wall([hand0], draws=draws, **kw))
    return st


# --- observation --------------------------------------------------------------------


def test_observation_exposes_only_own_hand():
    st = state_with("123m456p789s1122z", draws="3z")
    obs = Observation(st, 0)
    assert obs.counts == counts_of("123m456p789s11223z")
    snap = obs.snapshot()
    json.dumps(snap)  # serializable
    assert snap["hand"] == obs.counts
    assert snap["hand_sizes"] == [14, 13, 13, 13]
    for leak in ("wall", "ura", "call_choices", "counts", "keys"):
        assert not any(leak in k for k in snap if k != "hand")
    # other players' views see their own hand, not seat 0's
    assert Observation(st, 1).counts == st.counts[1]
    assert not hasattr(obs, "wall") and not hasattr(obs, "state")


def test_dora_from_indicator():
    got = [dora_from_indicator(i) for i in (0, 8, 26, 27, 30, 31, 33)]
    assert got == [1, 0, 18, 28, 27, 32, 31]


# --- full games -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "make",
    [
        lambda s: [RandomAgent(s + i) for i in range(4)],
        lambda s: [RuleBasedAgent("both", "honors", seed=s + i) for i in range(4)],
        lambda s: [
            RuleBasedAgent("pon", "sou", seed=s),
            RuleBasedAgent("chi", "terminals"),
            RuleBasedAgent(tsumogiri=True),
            RuleBasedAgent(keep="simples"),
        ],  # fmt: skip
        lambda s: [HeuristicAgent(), HeuristicAgent(), RandomAgent(s), RuleBasedAgent("both")],
    ],
)
def test_games_complete_and_replay(make):
    for seed in range(3):
        g, log = play_game(make(seed), seed=seed)
        assert g.over and sum(g.scores) == 100000
        again = GameLog.from_json(log.to_json()).replay()
        assert again.over and again.scores == g.scores and again.history == g.history


def test_readable_log():
    g, log = play_game([RandomAgent(i) for i in range(4)], seed=7)
    r = log.to_readable()
    json.dumps(r)
    assert len(r["rounds"]) == len(g.history)
    assert all("result" in rd for rd in r["rounds"])
    assert r["final"]["scores"] == g.scores
    assert r["agents"] == ["random"] * 4


def test_log_versions_and_iter_replay(tmp_path):
    g, log = play_game([RandomAgent(i) for i in range(4)], seed=3)
    path = tmp_path / "g.json"
    log.save(str(path))
    loaded = GameLog.load(str(path))
    results = [r for _g, _p, _a, r in loaded.iter_replay() if r is not None]
    assert results == [h[3] for h in g.history]
    bad = log.to_dict()
    bad["version"] = 99
    with pytest.raises(ValueError):
        GameLog.from_dict(bad)


def test_first_wall_scenario_logged():
    wall = make_wall(["123456789m1234p"], draws="5p", seed=1)
    t = Table([RandomAgent(i) for i in range(4)], seed=5, first_wall=wall)
    assert t.game.state.wall == wall
    log = t.play()
    assert GameLog.from_json(log.to_json()).replay().scores == t.game.scores


def test_auto_forced_does_not_change_log():
    logs = []
    for auto in (True, False):
        t = Table([RandomAgent(i) for i in range(4)], seed=11, auto_forced=auto)
        logs.append(t.play().actions)
    assert logs[0] == logs[1]


def test_illegal_agent_action_raises():
    class Bad(Agent):
        def act(self, obs, mask):
            return 79  # kyuushu, almost never legal

    t = Table([Bad(), Bad(), Bad(), Bad()], seed=0)
    with pytest.raises(ValueError, match="illegal"):
        while t.step():
            pass


# --- events -------------------------------------------------------------------------


class Recorder(RandomAgent):
    def __init__(self, seed):
        super().__init__(seed)
        self.events = []

    def act(self, obs, mask):
        # call whenever possible so call windows conflict often
        for a in (RON, PON, CHI_LOW, CHI_MID, CHI_HIGH):
            if mask >> a & 1:
                return a
        return super().act(obs, mask)

    def observe(self, obs, event):
        self.events.append(event)


def test_events():
    agents = [Recorder(i) for i in range(4)]
    failed = 0
    for seed in range(3):
        for a in agents:
            a.events.clear()
        t = Table(agents, seed=seed)
        t.play()
        n_rounds = len(t.game.history)
        for p, a in enumerate(agents):
            kinds = [e[0] for e in a.events]
            assert kinds.count("round_start") == n_rounds
            assert kinds.count("round_end") == n_rounds
            for kind, seat, act in a.events:
                if kind == "call_failed":
                    failed += 1
                    assert seat == p and act in (RON, PON, CHI_LOW, CHI_MID, CHI_HIGH, 42)
                if kind == "call":
                    assert act != PASS
    assert failed > 0  # chi overridden by pon happens with call-everything bots


# --- rule-based ---------------------------------------------------------------------


def test_rule_based_keep_and_tsumogiri():
    st = state_with("1234m1z2z3z4z5z6z7z1p", draws="9s")
    mask = st.legal_actions(0)
    a = RuleBasedAgent(keep="honors").act(Observation(st, 0), mask)
    assert discard_type(a) < 27
    a = RuleBasedAgent(tsumogiri=True).act(Observation(st, 0), mask)
    assert a == parse_tiles("9s")[0] >> 2
    with pytest.raises(ValueError):
        RuleBasedAgent(calls="sometimes")


def test_rule_based_riichi():
    st = state_with("123m456p789s1122z", draws="9m")
    mask = st.legal_actions(0)
    assert mask >> RIICHI & 1
    assert RuleBasedAgent().act(Observation(st, 0), mask) == RIICHI
    assert RuleBasedAgent(riichi=False).act(Observation(st, 0), mask) != RIICHI


# --- heuristic ----------------------------------------------------------------------


def test_heuristic_minimizes_shanten():
    from mahjong_playground.hand import shanten

    st = state_with("123m456p78s1122z3z", draws="9s")
    agent = HeuristicAgent(explain=True)
    assert agent.act(Observation(st, 0), st.legal_actions(0)) == RIICHI  # tenpai
    st.step(0, RIICHI)
    a = agent.act(Observation(st, 0), st.legal_actions(0))
    assert discard_type(a) == 29  # 3z keeps the 69s wait
    for seed in range(20):
        st = GameState(seed=seed)
        st.new_round()
        a = agent.act(Observation(st, 0), st.legal_actions(0))
        if a >= 37:
            continue
        after = []
        for b in range(37):
            if st.legal_actions(0) >> b & 1:
                c = st.counts[0][:]
                c[discard_type(b)] -= 1
                after.append(shanten(c))
        c = st.counts[0][:]
        c[discard_type(a)] -= 1
        assert shanten(c) == min(after)


def test_heuristic_folds_against_riichi():
    st = state_with("1379m2468p1357s5z", draws="2m")
    # opponent 1 in riichi with 5p and 2m in their pond
    st.riichi[1] = True
    st.discards[1] = [parse_tiles("5p")[0] >> 2, parse_tiles("2m")[0] >> 2]
    assert st.phase == SELF
    a = HeuristicAgent(fold_shanten=1).act(Observation(st, 0), st.legal_actions(0))
    assert discard_type(a) == parse_tiles("2m")[0] >> 2  # genbutsu


def test_heuristic_pons_yakuhai_only():
    st = state_with("", seed=0)
    obs = Observation(st, 1)
    # fake a call window on 5z (white dragon) with 2 in hand
    st.phase = 1
    st.window_tile = 31
    st.counts[1] = counts_of("123m456p789s5z5z1p2p")
    from mahjong_playground.hand import suit_keys

    st.keys[1] = suit_keys(st.counts[1])
    mask = (1 << PON) | (1 << PASS)
    assert HeuristicAgent().act(obs, mask) == PON
    st.window_tile = 0
    assert HeuristicAgent().act(obs, mask) == PASS


def test_game_first_wall_does_not_consume_rng():
    wall = make_wall(seed=3)
    a = Game(seed=9, first_wall=wall)
    assert a.state.wall == wall
    b = Game(seed=9)
    assert a.state.rng.state != b.state.rng.state  # b already shuffled once
